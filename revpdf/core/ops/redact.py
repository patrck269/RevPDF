"""Redaction: mark, find-and-mark, apply; sanitize hidden data."""
from __future__ import annotations

import re

import pymupdf

from revpdf.core.progress import ProgressFn, tick
from revpdf.core.session import ChangeSet, CommandError

PRESETS = {
    "Social Security numbers": r"\b\d{3}-\d{2}-\d{4}\b",
    "Email addresses": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    "US phone numbers": r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]\d{4}(?!\d)",
    "Credit card numbers": r"(?<!\d)(?:\d[ -]?){12,15}\d(?!\d)",
}


def mark(doc, pno: int, quads_or_rects, *, fill=(0, 0, 0), overlay_text: str = "") -> ChangeSet:
    page = doc[pno]
    n = 0
    for q in quads_or_rects:
        area = q if isinstance(q, pymupdf.Quad) else pymupdf.Rect(q)
        a = page.add_redact_annot(area, text=overlay_text or None, fill=fill, text_color=(1, 1, 1),
                                  cross_out=False)
        a.set_colors(stroke=(1, 0, 0))
        a.update()
        n += 1
    if not n:
        raise CommandError("Nothing to mark")
    return ChangeSet(pages=frozenset({pno}), annots=True)


def mark_many(doc, hits: list[tuple[int, pymupdf.Rect]], *, fill=(0, 0, 0), overlay_text: str = "") -> ChangeSet:
    by_page: dict[int, list[pymupdf.Rect]] = {}
    for pno, r in hits:
        by_page.setdefault(pno, []).append(r)
    if not by_page:
        raise CommandError("Nothing to mark")
    for pno, rects in by_page.items():
        mark(doc, pno, rects, fill=fill, overlay_text=overlay_text)
    return ChangeSet(pages=frozenset(by_page), annots=True)


def find_matches(doc, patterns: list[str], regex: bool, progress: ProgressFn | None = None,
                 case_sensitive: bool = False) -> list[tuple[int, pymupdf.Rect, str]]:
    """(pno, rect, matched text) for every occurrence; rects in unrotated page space."""
    pats = [p for p in patterns if p.strip()]
    out: list[tuple[int, pymupdf.Rect, str]] = []
    compiled = []
    if regex:
        try:
            compiled = [re.compile(p, 0 if case_sensitive else re.IGNORECASE) for p in pats]
        except re.error as e:
            raise CommandError(f"Invalid pattern: {e}") from e
    n = doc.page_count
    for pno in range(n):
        tick(progress, pno, n)
        page = doc[pno]
        if regex:
            text = page.get_text()
            found: set[str] = set()
            for rx in compiled:
                for m in rx.finditer(text):
                    s = m.group(0).strip()
                    if s:
                        found.add(s)
            needles = sorted(found)
        else:
            needles = pats
        seen: set[tuple] = set()
        for needle in needles:
            for line in needle.splitlines() or [needle]:
                for r in page.search_for(line):
                    if case_sensitive and line not in page.get_textbox(r + (-0.5, -0.5, 0.5, 0.5)):
                        continue
                    key = tuple(round(v, 1) for v in r)
                    if key not in seen:
                        seen.add(key)
                        out.append((pno, r, line))
    tick(progress, n, n)
    return out


def pages_with_marks(doc) -> list[int]:
    return [p.number for p in doc if any(True for _ in p.annots(types=[pymupdf.PDF_ANNOT_REDACT]))]


def apply(doc, progress: ProgressFn | None = None) -> ChangeSet:
    targets = pages_with_marks(doc)
    if not targets:
        raise CommandError("There are no areas marked for redaction")
    for i, pno in enumerate(targets):
        tick(progress, i, len(targets))
        doc[pno].apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)
    return ChangeSet(pages=None, annots=True)


SANITIZE_DEFAULTS = {
    "metadata": True,
    "xml_metadata": True,
    "attached_files": True,
    "embedded_files": True,
    "hidden_text": True,
    "javascript": True,
    "thumbnails": True,
    "remove_links": False,
    "reset_fields": False,
}


def sanitize(doc, **flags) -> ChangeSet:
    opts = dict(SANITIZE_DEFAULTS)
    opts.update(flags)
    doc.scrub(redactions=False, reset_responses=False, clean_pages=True, **opts)
    return ChangeSet(pages=None, toc=True, fields=True, annots=True)
