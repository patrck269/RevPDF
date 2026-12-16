"""Character-level text selection in unrotated PDF space."""
from __future__ import annotations

from dataclasses import dataclass

import pymupdf


@dataclass(frozen=True)
class Char:
    c: str
    rect: pymupdf.Rect
    line_id: int
    block_id: int

    @property
    def quad(self) -> pymupdf.Quad:
        return self.rect.quad


def page_chars(page: pymupdf.Page) -> list[Char]:
    out: list[Char] = []
    line_id = 0
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_PRESERVE_WHITESPACE
                        | pymupdf.TEXT_MEDIABOX_CLIP, sort=True)
    for bi, block in enumerate(raw["blocks"]):
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                for ch in span["chars"]:
                    out.append(Char(ch["c"], pymupdf.Rect(ch["bbox"]), line_id, bi))
            line_id += 1
    return out


def _dist2(r: pymupdf.Rect, p: pymupdf.Point) -> float:
    dx = max(r.x0 - p.x, 0, p.x - r.x1)
    dy = max(r.y0 - p.y, 0, p.y - r.y1)
    return dx * dx + dy * dy


def nearest(chars: list[Char], p: pymupdf.Point) -> int:
    """Index of the char closest to p (box distance, then distance to the box center)."""
    if not chars:
        return -1
    best, bi = None, 0
    for i, ch in enumerate(chars):
        r = ch.rect
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        key = (_dist2(r, p), (cx - p.x) ** 2 + (cy - p.y) ** 2)
        if best is None or key < best:
            best, bi = key, i
    return bi


def select(chars: list[Char], a: pymupdf.Point, b: pymupdf.Point) -> tuple[int, int]:
    """Inclusive (start, end) char indices between two points, caret-style.

    A char is included when the drag passes its horizontal midpoint.
    """
    if not chars:
        return (0, -1)
    i, j = nearest(chars, a), nearest(chars, b)
    if (i, a.x) > (j, b.x):
        i, j, a, b = j, i, b, a
    ri, rj = chars[i].rect, chars[j].rect
    if a.x > (ri.x0 + ri.x1) / 2 and i < j:
        i += 1
    if b.x < (rj.x0 + rj.x1) / 2 and j > i:
        j -= 1
    while i <= j and chars[i].c.isspace() and i < j:
        i += 1
    while j >= i and chars[j].c.isspace() and j > i:
        j -= 1
    return (i, j)


def word_at(chars: list[Char], idx: int) -> tuple[int, int]:
    if idx < 0 or idx >= len(chars) or chars[idx].c.isspace():
        return (idx, idx)
    s = e = idx
    lid = chars[idx].line_id
    while s > 0 and chars[s - 1].line_id == lid and not chars[s - 1].c.isspace():
        s -= 1
    while e + 1 < len(chars) and chars[e + 1].line_id == lid and not chars[e + 1].c.isspace():
        e += 1
    return (s, e)


def line_at(chars: list[Char], idx: int) -> tuple[int, int]:
    if idx < 0 or idx >= len(chars):
        return (idx, idx)
    lid = chars[idx].line_id
    s = e = idx
    while s > 0 and chars[s - 1].line_id == lid:
        s -= 1
    while e + 1 < len(chars) and chars[e + 1].line_id == lid:
        e += 1
    return (s, e)


def selection_text(chars: list[Char], s: int, e: int) -> str:
    parts: list[str] = []
    prev = None
    for ch in chars[s : e + 1]:
        if prev is not None and ch.line_id != prev:
            parts.append("\n")
        parts.append(ch.c)
        prev = ch.line_id
    return "".join(parts)


def selection_quads(chars: list[Char], s: int, e: int) -> list[pymupdf.Quad]:
    quads: list[pymupdf.Quad] = []
    cur: pymupdf.Rect | None = None
    prev = None
    for ch in chars[s : e + 1]:
        if ch.line_id != prev:
            if cur is not None:
                quads.append(cur.quad)
            cur = pymupdf.Rect(ch.rect)
            prev = ch.line_id
        else:
            cur |= ch.rect
    if cur is not None:
        quads.append(cur.quad)
    return quads
