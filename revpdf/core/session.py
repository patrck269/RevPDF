"""Document session: working copy, append-only undo history, save.

Every command runs against ``self.doc``, is written with ``saveIncr()``, then the
handle is closed and reopened. The working file therefore only ever grows by one
incremental section per command; undo truncates it to the previous length and redo
re-appends the saved section bytes. Never keep PyMuPDF objects across commands:
``self.doc`` is replaced after every execute/undo/redo.
"""
from __future__ import annotations

import json
import msvcrt
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pymupdf
from PySide6.QtCore import QObject, Signal

from revpdf import paths


@dataclass(frozen=True)
class ChangeSet:
    pages: frozenset[int] | None = None  # None = page set/order changed or unknown
    toc: bool = False
    fields: bool = False
    annots: bool = False


ALL_CHANGED = ChangeSet(pages=None, toc=True, fields=True, annots=True)


class CommandError(Exception):
    pass


@dataclass
class SecuritySettings:
    encryption: int
    user_pw: str | None
    owner_pw: str | None
    permissions: int


def _forms_js_enabled() -> bool:
    try:
        from revpdf.settings import settings

        return settings.forms_js
    except Exception:
        return True


def _is_encrypted(doc: pymupdf.Document) -> bool:
    return bool((doc.metadata or {}).get("encryption"))


def _starts_with(path: str, prefix_path: str) -> bool:
    """True when file `path` begins with the exact bytes of file `prefix_path`."""
    if os.path.getsize(path) < os.path.getsize(prefix_path):
        return False
    chunk = 1 << 20
    with open(prefix_path, "rb") as a, open(path, "rb") as b:
        while True:
            ca = a.read(chunk)
            if not ca:
                return True
            if b.read(len(ca)) != ca:
                return False


class DocumentSession(QObject):
    changed = Signal(object)
    history_changed = Signal()
    dirty_changed = Signal(bool)

    # ------------------------------------------------------------------ creation
    def __init__(self, session_dir: Path):
        super().__init__()
        self.session_dir = Path(session_dir)
        self.work = str(self.session_dir / "work.pdf")
        self.doc: pymupdf.Document | None = None
        self.source_path: str | None = None
        self.title = "Untitled.pdf"
        self.revision = 0
        self.page_rev: list[int] = []
        self.has_signatures = False
        self.needs_rewrite = False
        self.security: SecuritySettings | None = None
        self.auth_level = 0
        self.password: str | None = None
        self.layer_states: dict[int, bool] = {}
        self.marks: list[int] = []
        self.labels: list[str] = []
        # per history position: "" (base), "a" (appended section in rev_NNNN.bin) or
        # "r" (whole-file replacement: rev_NNNN.full after, pre_NNNN.full before), used when
        # MuPDF refuses an incremental save (e.g. after applying redactions)
        self.kinds: list[str] = []
        self.pos = 0
        self.saved_pos = 0
        self._lock_fd: int | None = None
        self._closed = False

    @staticmethod
    def _new_dir() -> Path:
        d = paths.sessions_dir() / uuid.uuid4().hex
        d.mkdir(parents=True)
        return d

    def _take_lock(self) -> None:
        fd = os.open(str(self.session_dir / "lock"), os.O_RDWR | os.O_CREAT)
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"L")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(fd)
            raise
        self._lock_fd = fd

    def _release_lock(self) -> None:
        if self._lock_fd is not None:
            try:
                os.lseek(self._lock_fd, 0, os.SEEK_SET)
                msvcrt.locking(self._lock_fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            os.close(self._lock_fd)
            self._lock_fd = None

    @classmethod
    def open(cls, path: str, password_cb: Callable[[], str | None]) -> "DocumentSession":
        src = pymupdf.open(path)
        try:
            if not src.is_pdf:
                data = src.convert_to_pdf()
                return cls.from_bytes(data, Path(path).stem + ".pdf")
            password = None
            auth = 0
            if src.needs_pass:
                for _ in range(3):
                    pw = password_cb()
                    if pw is None:
                        break
                    rc = src.authenticate(pw)
                    if rc:
                        password, auth = pw, rc
                        break
                if not auth:
                    raise CommandError("Incorrect password")
            elif _is_encrypted(src):
                auth = 2  # opened without a password: user-level access
            s = cls(cls._new_dir())
            s._take_lock()
            s.source_path = os.path.abspath(path)
            s.title = Path(path).name
            s.password = password
            s.auth_level = auth
            if src.is_repaired or not src.can_save_incrementally():
                src.save(s.work, garbage=0, encryption=pymupdf.PDF_ENCRYPT_KEEP)
            else:
                shutil.copyfile(path, s.work)
        finally:
            src.close()
        s._start_history(saved=True)
        return s

    @classmethod
    def from_bytes(cls, data: bytes, title: str) -> "DocumentSession":
        s = cls(cls._new_dir())
        s._take_lock()
        s.title = title
        tmp = pymupdf.open(stream=data, filetype="pdf")
        try:
            if tmp.is_repaired or not tmp.can_save_incrementally() or tmp.needs_pass:
                tmp.save(s.work, garbage=0)
            else:
                Path(s.work).write_bytes(data)
        finally:
            tmp.close()
        s._start_history(saved=False)
        return s

    @classmethod
    def recover(cls, session_dir: str, password_cb: Callable[[], str | None] | None = None) -> "DocumentSession":
        s = cls(Path(session_dir))
        s._take_lock()
        meta = json.loads((s.session_dir / "meta.json").read_text(encoding="utf-8"))
        s.source_path = meta.get("source_path")
        s.title = meta.get("title") or "Recovered.pdf"
        s.marks = list(meta["marks"])
        s.labels = list(meta["labels"])
        s.kinds = list(meta.get("kinds") or ([""] + ["a"] * (len(s.marks) - 1)))
        s.pos = int(meta["pos"])
        s.saved_pos = int(meta["saved_pos"])
        s.has_signatures = bool(meta.get("has_signatures"))
        s.needs_rewrite = bool(meta.get("needs_rewrite"))
        s._rebuild_work()
        probe = pymupdf.open(s.work)
        try:
            if probe.needs_pass:
                for _ in range(3):
                    pw = password_cb() if password_cb else None
                    if pw is None:
                        break
                    rc = probe.authenticate(pw)
                    if rc:
                        s.password, s.auth_level = pw, rc
                        break
                if not s.auth_level:
                    s._release_lock()
                    raise CommandError("Incorrect password")
            elif _is_encrypted(probe):
                s.auth_level = 2
        finally:
            probe.close()
        s._reopen()
        s.page_rev = [0] * s.doc.page_count
        return s

    def _rebuild_work(self) -> None:
        """Reconstruct work.pdf for self.pos from the history files (crash recovery)."""
        last_r = max((i for i in range(1, self.pos + 1) if self.kinds[i] == "r"), default=0)
        if last_r:
            shutil.copyfile(self._full_file("rev", last_r), self.work)
            with open(self.work, "ab") as f:
                for i in range(last_r + 1, self.pos + 1):
                    f.write(self._rev_file(i).read_bytes())
            return
        later_r = min((i for i in range(self.pos + 1, len(self.kinds)) if self.kinds[i] == "r"), default=0)
        if later_r and self._full_file("pre", later_r).exists():
            shutil.copyfile(self._full_file("pre", later_r), self.work)
        with open(self.work, "r+b") as f:
            f.truncate(self.marks[self.pos])

    def _start_history(self, saved: bool) -> None:
        self.marks = [os.path.getsize(self.work)]
        self.labels = [""]
        self.kinds = [""]
        self.pos = 0
        self.saved_pos = 0 if saved else -1
        self._reopen()
        flags = self.doc.get_sigflags()
        self.has_signatures = flags > 0 and bool(flags & 1)
        self.page_rev = [0] * self.doc.page_count
        self._write_meta()

    # ------------------------------------------------------------------ internals
    def _reopen(self) -> None:
        doc = pymupdf.open(self.work)
        if doc.needs_pass and self.password is not None:
            doc.authenticate(self.password)
        if _forms_js_enabled() and doc.is_pdf:
            try:
                pymupdf.mupdf.pdf_enable_js(pymupdf._as_pdf_document(doc))
            except Exception:
                pass
        for number, on in self.layer_states.items():
            try:
                doc.set_layer_ui_config(number, action=0 if on else 2)
            except Exception:
                pass
        self.doc = doc

    def _close_doc(self) -> None:
        if self.doc is not None:
            self.doc.close()
            self.doc = None

    def _rev_file(self, index: int) -> Path:
        return self.session_dir / f"rev_{index:04d}.bin"

    def _full_file(self, prefix: str, index: int) -> Path:
        return self.session_dir / f"{prefix}_{index:04d}.full"

    def _write_meta(self) -> None:
        meta = {
            "source_path": self.source_path,
            "title": self.title,
            "marks": self.marks,
            "labels": self.labels,
            "kinds": self.kinds,
            "pos": self.pos,
            "saved_pos": self.saved_pos,
            "has_signatures": self.has_signatures,
            "needs_rewrite": self.needs_rewrite,
        }
        tmp = self.session_dir / "meta.json.tmp"
        tmp.write_text(json.dumps(meta), encoding="utf-8")
        os.replace(tmp, self.session_dir / "meta.json")

    def _bump_pages(self, cs: ChangeSet) -> None:
        self.revision += 1
        count = self.doc.page_count
        if cs.pages is None or len(self.page_rev) != count:
            self.page_rev = [self.revision] * count
        else:
            for p in cs.pages:
                if 0 <= p < count:
                    self.page_rev[p] = self.revision

    def _drop_redo(self) -> None:
        for i in range(self.pos + 1, len(self.marks)):
            self._rev_file(i).unlink(missing_ok=True)
            self._full_file("rev", i).unlink(missing_ok=True)
            self._full_file("pre", i).unlink(missing_ok=True)
        del self.marks[self.pos + 1 :]
        del self.labels[self.pos + 1 :]
        del self.kinds[self.pos + 1 :]

    def _record(self, label: str, cs: ChangeSet) -> None:
        """Working file has grown by one section: add it to the history."""
        was_dirty = self.is_dirty
        new = os.path.getsize(self.work)
        if new == self.marks[self.pos]:
            self._reopen()
            return
        self._drop_redo()
        with open(self.work, "rb") as f:
            f.seek(self.marks[self.pos])
            self._rev_file(self.pos + 1).write_bytes(f.read(new - self.marks[self.pos]))
        self.marks.append(new)
        self.labels.append(label)
        self.kinds.append("a")
        self.pos += 1
        self._reopen()
        self._bump_pages(cs)
        self._write_meta()
        self._emit(cs, was_dirty)

    def _emit(self, cs: ChangeSet, was_dirty: bool) -> None:
        self.changed.emit(cs)
        self.history_changed.emit()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)

    def _record_replace(self, label: str, cs: ChangeSet) -> None:
        """MuPDF refuses an incremental save: store the whole new file as one history entry."""
        was_dirty = self.is_dirty
        i = self.pos + 1
        self._drop_redo()
        post = self._full_file("rev", i)
        self.doc.save(str(post), garbage=0, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        self._close_doc()
        os.replace(self.work, self._full_file("pre", i))  # untouched file = state at self.pos
        shutil.copyfile(post, self.work)
        self.marks.append(os.path.getsize(self.work))
        self.labels.append(label)
        self.kinds.append("r")
        self.pos = i
        self._reopen()
        self._bump_pages(ALL_CHANGED if cs.pages is None else cs)
        self._write_meta()
        self._emit(cs, was_dirty)

    def _reset_history(self, saved_pos: int) -> None:
        for pattern in ("rev_*.bin", "rev_*.full", "pre_*.full"):
            for f in self.session_dir.glob(pattern):
                f.unlink()
        self.marks = [os.path.getsize(self.work)]
        self.labels = [""]
        self.kinds = [""]
        self.pos = 0
        self.saved_pos = saved_pos
        self._reopen()
        self._write_meta()

    # ------------------------------------------------------------------ commands
    def execute(self, label: str, fn: Callable[[pymupdf.Document], ChangeSet]) -> None:
        try:
            cs = fn(self.doc)
        except Exception as e:
            self._close_doc()
            self._reopen()
            raise CommandError(str(e)) from e
        if cs is None:
            cs = ALL_CHANGED
        if not self.doc.can_save_incrementally():
            self._record_replace(label, cs)
            return
        self.doc.saveIncr()
        self._close_doc()
        self._record(label, cs)

    def execute_external(self, label: str, fn: Callable[[str, str], None], changes: ChangeSet) -> None:
        self._close_doc()
        out = self.work + ".ext"
        try:
            fn(self.work, out)
            if not _starts_with(out, self.work):
                raise CommandError("External step did not produce an incremental update")
        except BaseException as e:
            Path(out).unlink(missing_ok=True)
            self._reopen()
            if isinstance(e, CommandError):
                raise
            if isinstance(e, Exception):
                raise CommandError(str(e)) from e
            raise
        os.replace(out, self.work)
        self._record(label, changes)

    @property
    def can_undo(self) -> bool:
        return self.pos > 0

    @property
    def can_redo(self) -> bool:
        return self.pos < len(self.marks) - 1

    @property
    def undo_label(self) -> str:
        return self.labels[self.pos] if self.can_undo else ""

    @property
    def redo_label(self) -> str:
        return self.labels[self.pos + 1] if self.can_redo else ""

    @property
    def is_dirty(self) -> bool:
        return self.pos != self.saved_pos or self.security is not None

    def undo(self) -> None:
        if not self.can_undo:
            return
        was_dirty = self.is_dirty
        self._close_doc()
        if self.kinds[self.pos] == "r":
            shutil.copyfile(self._full_file("pre", self.pos), self.work)
        else:
            with open(self.work, "r+b") as f:
                f.truncate(self.marks[self.pos - 1])
        self.pos -= 1
        self._after_history_move(was_dirty)

    def redo(self) -> None:
        if not self.can_redo:
            return
        was_dirty = self.is_dirty
        self._close_doc()
        if self.kinds[self.pos + 1] == "r":
            shutil.copyfile(self._full_file("rev", self.pos + 1), self.work)
        else:
            with open(self.work, "ab") as f:
                f.write(self._rev_file(self.pos + 1).read_bytes())
        self.pos += 1
        self._after_history_move(was_dirty)

    def _after_history_move(self, was_dirty: bool) -> None:
        self._reopen()
        self._bump_pages(ALL_CHANGED)
        self._write_meta()
        self._emit(ALL_CHANGED, was_dirty)

    def refresh_view(self) -> None:
        """Re-render every page without a document change (e.g. layer visibility)."""
        cs = ChangeSet(pages=frozenset(range(self.doc.page_count)))
        self._bump_pages(cs)
        self.changed.emit(cs)

    # ------------------------------------------------------------------ security
    def can(self, perm: int) -> bool:
        return self.auth_level != 2 or bool(self.doc.permissions & perm)

    def unlock(self, owner_pw: str) -> bool:
        if self.doc.authenticate(owner_pw) & 4:
            self.password = owner_pw
            self.auth_level = 4
            self.changed.emit(ChangeSet(pages=frozenset()))
            return True
        return False

    def set_security(self, sec: SecuritySettings | None) -> None:
        was_dirty = self.is_dirty
        self.security = sec
        self.history_changed.emit()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)

    # ------------------------------------------------------------------ saving
    def save(self, path: str | None = None) -> None:
        target = path or self.source_path
        if not target:
            raise CommandError("No file name")
        target = os.path.abspath(target)
        was_dirty = self.is_dirty
        temp = target + ".revpdf-tmp"
        sec = self.security
        rewrite = self.needs_rewrite or sec is not None
        try:
            if self.has_signatures and not rewrite:
                shutil.copyfile(self.work, temp)
            else:
                kw: dict = dict(garbage=4 if self.needs_rewrite else 3, deflate=True, use_objstms=True)
                if sec is None:
                    kw["encryption"] = pymupdf.PDF_ENCRYPT_KEEP
                else:
                    kw["encryption"] = sec.encryption
                    if sec.encryption != pymupdf.PDF_ENCRYPT_NONE:
                        kw["owner_pw"] = sec.owner_pw or sec.user_pw or ""
                        kw["user_pw"] = sec.user_pw or ""
                        kw["permissions"] = sec.permissions
                self.doc.save(temp, **kw)
            os.replace(temp, target)
        except PermissionError as e:
            Path(temp).unlink(missing_ok=True)
            raise CommandError(f"Cannot write {target}: the file is open in another program") from e
        except Exception:
            Path(temp).unlink(missing_ok=True)
            raise
        self.source_path = target
        self.title = Path(target).name
        self.saved_pos = self.pos
        if rewrite:
            self._close_doc()
            shutil.copyfile(target, self.work)
            if sec is not None:
                if sec.encryption == pymupdf.PDF_ENCRYPT_NONE:
                    self.password, self.auth_level = None, 0
                else:
                    self.password = sec.owner_pw or sec.user_pw or ""
                    self.auth_level = 4
            self.needs_rewrite = False
            self.security = None
            self._reset_history(saved_pos=0)
            self._bump_pages(ALL_CHANGED)
            self.changed.emit(ALL_CHANGED)
            self.history_changed.emit()
        else:
            self._write_meta()
            self.history_changed.emit()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)

    def export_bytes(self) -> bytes:
        return self.doc.tobytes(garbage=3, deflate=True, use_objstms=True)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._close_doc()
        self._release_lock()
        shutil.rmtree(self.session_dir, ignore_errors=True)
