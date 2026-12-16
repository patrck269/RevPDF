"""Combine files (PDFs, images, Office documents) into a new PDF."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from revpdf.core.ops import pages
from revpdf.core.session import CommandError

OFFICE_EXT = {".doc", ".docx", ".rtf", ".odt", ".txt", ".xls", ".xlsx", ".csv", ".ppt", ".pptx"}
FILTER = ("Supported files (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.xps *.epub "
          "*.doc *.docx *.rtf *.odt *.txt *.xls *.xlsx *.csv *.ppt *.pptx);;All files (*)")


def build_combined(entries: list[tuple[str, str]], add_bookmarks: bool, password_cb=None) -> bytes:
    """entries: (path, range text or '') -> PDF bytes. Office files are converted first."""
    resolved: list[tuple[str, str | None, list[int] | None, str]] = []
    with tempfile.TemporaryDirectory(prefix="revpdf-combine-") as tmp:
        for i, (path, rng) in enumerate(entries):
            src = path
            if Path(path).suffix.lower() in OFFICE_EXT:
                from revpdf.core.ops import create

                src = os.path.join(tmp, f"{i:03d}_{Path(path).stem}.pdf")
                create.office_to_pdf(path, src)
            password = None
            d = pymupdf.open(src)
            try:
                if d.needs_pass:
                    password = password_cb(Path(path).name) if password_cb else None
                    if not password or not d.authenticate(password):
                        raise CommandError(f"{Path(path).name} is password protected")
                count = d.page_count  # images and other formats convert to one PDF page per page
            finally:
                d.close()
            pnos = pages.parse_ranges(rng, count) if rng.strip() else None
            resolved.append((src, password, pnos, Path(path).stem))
        return pages.combine(resolved, add_bookmarks)


class CombineDialog(QDialog):
    def __init__(self, win, initial: list[str] | None = None):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Combine Files")
        self.resize(640, 420)
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.range = QLineEdit()
        self.range.setPlaceholderText("All pages")
        self.range.textEdited.connect(self._range_edited)
        self.list.currentItemChanged.connect(self._current_changed)
        btns = QVBoxLayout()
        for text, fn in (("Add Files…", self._add), ("Remove", self._remove), ("Move Up", lambda: self._move(-1)),
                         ("Move Down", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        top = QHBoxLayout()
        top.addWidget(self.list, 1)
        top.addLayout(btns)
        rrow = QHBoxLayout()
        rrow.addWidget(QLabel("Pages of selected file:"))
        rrow.addWidget(self.range, 1)
        self.bookmarks = QCheckBox("Add a bookmark for each file")
        self.bookmarks.setChecked(True)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = bb.addButton("Combine", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(rrow)
        lay.addWidget(self.bookmarks)
        lay.addWidget(bb)
        for p in initial or []:
            self.add_path(p)

    def add_path(self, path: str) -> None:
        it = QListWidgetItem(os.path.basename(path))
        it.setToolTip(path)
        it.setData(Qt.ItemDataRole.UserRole, [path, ""])
        self.list.addItem(it)

    def entries(self) -> list[tuple[str, str]]:
        return [tuple(self.list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.list.count())]

    def _add(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add Files", "", FILTER)
        for p in paths:
            self.add_path(p)

    def _remove(self) -> None:
        r = self.list.currentRow()
        if r >= 0:
            self.list.takeItem(r)

    def _move(self, step: int) -> None:
        r = self.list.currentRow()
        n = r + step
        if r < 0 or not (0 <= n < self.list.count()):
            return
        it = self.list.takeItem(r)
        self.list.insertItem(n, it)
        self.list.setCurrentRow(n)

    def _current_changed(self, cur, _prev) -> None:
        self.range.setText(cur.data(Qt.ItemDataRole.UserRole)[1] if cur else "")

    def _range_edited(self, text: str) -> None:
        it = self.list.currentItem()
        if it is not None:
            path, _ = it.data(Qt.ItemDataRole.UserRole)
            it.setData(Qt.ItemDataRole.UserRole, [path, text])
            it.setText(os.path.basename(path) + (f"  (pages {text})" if text.strip() else ""))

    def accept(self) -> None:
        entries = self.entries()
        if not entries:
            self.win.warn("Add at least one file.")
            return
        try:
            data = build_combined(entries, self.bookmarks.isChecked(), self._password)
        except (ValueError, CommandError, RuntimeError, OSError) as e:
            self.win.warn(str(e))
            return
        except Exception as e:  # COM/Office failures surface as pywintypes errors
            self.win.warn(f"Could not combine the files: {e}")
            return
        self.win.open_bytes(data, "Combined.pdf")
        super().accept()

    def _password(self, name: str) -> str | None:
        from revpdf.ui.dialogs.password import ask_password

        return ask_password(self, name)
