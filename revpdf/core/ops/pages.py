"""Page organization operations. Each mutating op returns a ChangeSet."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import pymupdf

from revpdf.core.geometry import to_pdf
from revpdf.core.session import ChangeSet, CommandError

_STRUCT = ChangeSet(pages=None, toc=True)


def _open_source(path: str, password: str | None) -> pymupdf.Document:
    src = pymupdf.open(path)
    if not src.is_pdf:
        data = src.convert_to_pdf()
        src.close()
        return pymupdf.open(stream=data, filetype="pdf")
    if src.needs_pass and not (password and src.authenticate(password)):
        src.close()
        raise CommandError(f"{Path(path).name} is password protected")
    return src


def rotate(doc, pnos: list[int], delta: int) -> ChangeSet:
    for p in pnos:
        page = doc[p]
        page.set_rotation((page.rotation + delta) % 360)
    return ChangeSet(pages=frozenset(pnos))


def delete(doc, pnos) -> ChangeSet:
    sel = sorted(set(pnos))
    if len(sel) >= doc.page_count:
        raise CommandError("A document must keep at least one page")
    doc.delete_pages(sel)
    return _STRUCT


def move(doc, pnos: list[int], before: int) -> ChangeSet:
    moving = sorted(set(pnos))
    ms = set(moving)
    others = [i for i in range(doc.page_count) if i not in ms]
    k = sum(1 for i in others if i < before)
    order = others[:k] + moving + others[k:]
    if order != list(range(doc.page_count)):
        doc.select(order)
    return _STRUCT


def duplicate(doc, pnos) -> ChangeSet:
    for p in sorted(set(pnos), reverse=True):
        to = p + 1 if p + 1 < doc.page_count else -1
        doc.fullcopy_page(p, to)
    return _STRUCT


def reverse(doc) -> ChangeSet:
    doc.select(list(range(doc.page_count - 1, -1, -1)))
    return _STRUCT


def insert_blank(doc, at: int, width: float, height: float, count: int = 1) -> ChangeSet:
    for i in range(count):
        pos = at + i
        doc.new_page(pno=pos if pos < doc.page_count else -1, width=width, height=height)
    return _STRUCT


def insert_file(doc, path: str, at: int, password: str | None = None, from_page: int = 0,
                to_page: int = -1) -> ChangeSet:
    src = _open_source(path, password)
    try:
        last = src.page_count - 1 if to_page < 0 else min(to_page, src.page_count - 1)
        start = -1 if at >= doc.page_count else at
        doc.insert_pdf(src, from_page=from_page, to_page=last, start_at=start)
    finally:
        src.close()
    return _STRUCT


def replace(doc, pnos, path, password=None) -> ChangeSet:
    sel = sorted(set(pnos))
    at = sel[0]
    src = _open_source(path, password)
    src.close()
    if len(sel) < doc.page_count:
        doc.delete_pages(sel)
        insert_file(doc, path, at, password)
    else:  # replacing every page: insert first, then delete the originals
        n = doc.page_count
        insert_file(doc, path, n, password)
        doc.delete_pages(list(range(n)))
    return _STRUCT


def _set_crop(page: pymupdf.Page, rect_pdf: pymupdf.Rect) -> None:
    """rect_pdf is in unrotated page space (relative to the current crop box, like all
    other page geometry); set_cropbox wants MediaBox-based coordinates."""
    off = page.cropbox_position
    r = pymupdf.Rect(rect_pdf) + (off.x, off.y, off.x, off.y)
    r &= page.mediabox
    if r.is_empty or r.width < 1 or r.height < 1:
        raise CommandError("The crop area is outside the page")
    page.set_cropbox(r)


def crop(doc, pnos, rect_pdf: pymupdf.Rect) -> ChangeSet:
    for p in pnos:
        _set_crop(doc[p], rect_pdf)
    return ChangeSet(pages=frozenset(pnos))


def crop_each(doc, rects: dict[int, pymupdf.Rect]) -> ChangeSet:
    """Per-page crop rects in unrotated page space."""
    for p, r in rects.items():
        _set_crop(doc[p], r)
    return ChangeSet(pages=frozenset(rects))


def white_margin_rect(page: pymupdf.Page, threshold: int = 250) -> pymupdf.Rect | None:
    """Unrotated page-space rect of the non-white content (None for a blank page)."""
    pix = page.get_pixmap(dpi=72, alpha=False, colorspace=pymupdf.csGRAY)
    w, h, stride = pix.width, pix.height, pix.stride
    data = pix.samples_mv
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(h):
        row = data[y * stride: y * stride + w]
        dark = [i for i, v in enumerate(row) if v < threshold]
        if dark:
            y0 = min(y0, y)
            y1 = y
            x0 = min(x0, dark[0])
            x1 = max(x1, dark[-1])
    if x1 < 0:
        return None
    sx, sy = page.rect.width / w, page.rect.height / h
    disp = pymupdf.Rect(x0 * sx, y0 * sy, (x1 + 1) * sx, (y1 + 1) * sy)
    return to_pdf(page, disp)


def combine(entries: list[tuple[str, str | None, list[int] | None, str]], add_bookmarks: bool) -> bytes:
    """entries: (pdf_or_image_path, password, 0-based page list or None for all, bookmark title)."""
    out = pymupdf.open()
    toc: list[list] = []
    try:
        for path, password, pnos, title in entries:
            src = _open_source(path, password)
            try:
                start = out.page_count
                sel = list(range(src.page_count)) if pnos is None else [p for p in pnos if p < src.page_count]
                for a, b in _runs(sel):
                    out.insert_pdf(src, from_page=a, to_page=b)
                if add_bookmarks and out.page_count > start:
                    toc.append([1, title, start + 1])
            finally:
                src.close()
        if out.page_count == 0:
            raise CommandError("No pages to combine")
        if add_bookmarks:
            out.set_toc(toc)
        return out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()


def set_labels(doc, rules: list[dict]) -> ChangeSet:
    doc.set_page_labels(rules)
    return ChangeSet(pages=None)


def _runs(pnos: list[int]) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    for p in pnos:
        if runs and p == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], p)
        else:
            runs.append((p, p))
    return runs


def extract(doc, pnos) -> bytes:
    out = pymupdf.open()
    try:
        for a, b in _runs(list(pnos)):
            out.insert_pdf(doc, from_page=a, to_page=b)
        return out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()


def _safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|]', "_", s).strip().strip(".")
    return s[:120] or "untitled"


def split(doc, mode: Literal["count", "bookmarks", "ranges"], *, count: int = 1,
          ranges: list[tuple[int, int]] | None = None, stem: str = "part") -> list[tuple[str, bytes]]:
    n = doc.page_count
    parts: list[tuple[str, list[int]]] = []
    if mode == "count":
        if count < 1:
            raise CommandError("Pages per file must be at least 1")
        for k, start in enumerate(range(0, n, count), 1):
            parts.append((f"{stem}_{k:03d}", list(range(start, min(start + count, n)))))
    elif mode == "bookmarks":
        tops = [(t, pg - 1) for lvl, t, pg, *_ in doc.get_toc(simple=True) if lvl == 1 and pg >= 1]
        if not tops:
            raise CommandError("The document has no top-level bookmarks")
        tops.sort(key=lambda x: x[1])
        if tops[0][1] > 0:
            tops.insert(0, (f"{stem}_front", 0))
        used: set[str] = set()
        for i, (title, start) in enumerate(tops):
            end = tops[i + 1][1] - 1 if i + 1 < len(tops) else n - 1
            if end < start:
                continue
            name = _safe_name(title)
            base, k = name, 2
            while name.lower() in used:
                name, k = f"{base} ({k})", k + 1
            used.add(name.lower())
            parts.append((name, list(range(start, end + 1))))
    elif mode == "ranges":
        for k, (a, b) in enumerate(ranges or [], 1):
            parts.append((f"{stem}_{k:03d}", list(range(a, b + 1))))
    else:
        raise ValueError(mode)
    return [(name + ".pdf", extract(doc, pn)) for name, pn in parts]


def parse_ranges(text: str, page_count: int) -> list[int]:
    """'1-3,7,10-' (1-based, inclusive) -> sorted unique 0-based indices."""
    out: set[int] = set()
    text = text.strip()
    if not text:
        raise ValueError("Empty page range")
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else page_count
        elif part.isdigit():
            a = b = int(part)
        else:
            raise ValueError(f"Invalid page range: {part!r}")
        if a < 1 or b > page_count or a > b:
            raise ValueError(f"Page range {part!r} is outside 1-{page_count}")
        out.update(range(a - 1, b))
    if not out:
        raise ValueError("Empty page range")
    return sorted(out)


def parse_range_groups(text: str, page_count: int) -> list[tuple[int, int]]:
    """'1-3,4-6' -> [(0,2),(3,5)]: each comma part is one group (for split by ranges)."""
    groups = []
    for part in text.split(","):
        if part.strip():
            pn = parse_ranges(part, page_count)
            groups.append((pn[0], pn[-1]))
    if not groups:
        raise ValueError("Empty page range")
    return groups
