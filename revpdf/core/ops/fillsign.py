"""Fill & Sign: text, marks and signature images written as page content.

Positions arrive in unrotated PDF space; shapes are laid out in display space so they
appear upright on rotated pages. Saved signatures are PNG files in ``signatures_dir()``.
"""
from __future__ import annotations

import io
import uuid
from pathlib import Path
from typing import Literal

import pymupdf

from revpdf import paths
from revpdf.core import geometry
from revpdf.core.session import ChangeSet, CommandError

MARK_KINDS = ("check", "cross", "dot", "line")
MARK_WIDTH = 1.5
TEXT_FONT = "helv"
# typographic ascent and line spacing of Helvetica/Arial (em units): matches the inline editor
TEXT_ASCENT = 0.905
TEXT_LINE_HEIGHT = 1.15


def place_text(doc: pymupdf.Document, pno: int, point: pymupdf.Point, text: str, fontsize: float = 12) -> ChangeSet:
    """Write ``text`` with its top-left corner (as displayed) at ``point``."""
    text = text.rstrip()
    if not text:
        raise CommandError("There is no text to place")
    page = doc[pno]
    top_left = geometry.to_display(page, pymupdf.Point(point))
    baseline = geometry.to_pdf(page, top_left + (0, fontsize * TEXT_ASCENT))
    page.insert_text(baseline, text, fontname=TEXT_FONT, fontsize=fontsize, color=(0, 0, 0),
                     rotate=page.rotation, lineheight=TEXT_LINE_HEIGHT)
    return ChangeSet(pages=frozenset({pno}))


def place_mark(doc: pymupdf.Document, pno: int, rect: pymupdf.Rect,
               kind: Literal["check", "cross", "dot", "line"]) -> ChangeSet:
    if kind not in MARK_KINDS:
        raise CommandError(f"Unknown mark {kind!r}")
    page = doc[pno]
    d = geometry.to_display(page, pymupdf.Rect(rect))  # lay the mark out as displayed
    w, h = d.width, d.height

    def P(fx: float, fy: float) -> pymupdf.Point:
        return geometry.to_pdf(page, pymupdf.Point(d.x0 + fx * w, d.y0 + fy * h))

    shape = page.new_shape()
    if kind == "check":
        shape.draw_polyline([P(0.1, 0.55), P(0.4, 0.85), P(0.9, 0.15)])
        shape.finish(color=(0, 0, 0), width=MARK_WIDTH, closePath=False, lineCap=1, lineJoin=1)
    elif kind == "cross":
        shape.draw_line(P(0.15, 0.15), P(0.85, 0.85))
        shape.draw_line(P(0.85, 0.15), P(0.15, 0.85))
        shape.finish(color=(0, 0, 0), width=MARK_WIDTH, lineCap=1)
    elif kind == "dot":
        shape.draw_circle(P(0.5, 0.5), min(w, h) * 0.25)
        shape.finish(color=(0, 0, 0), fill=(0, 0, 0), width=0)
    else:
        shape.draw_line(P(0.0, 0.5), P(1.0, 0.5))
        shape.finish(color=(0, 0, 0), width=MARK_WIDTH, lineCap=1)
    shape.commit()
    return ChangeSet(pages=frozenset({pno}))


def place_signature(doc: pymupdf.Document, pno: int, rect: pymupdf.Rect, png: bytes) -> ChangeSet:
    """Insert a (transparent) signature image upright into ``rect``."""
    page = doc[pno]
    r = pymupdf.Rect(rect)
    if r.is_empty or r.width < 1 or r.height < 1:
        raise CommandError("The signature rectangle is empty")
    page.insert_image(r, stream=png, rotate=page.rotation, keep_proportion=True)
    return ChangeSet(pages=frozenset({pno}))


# ---------------------------------------------------------------- saved signatures
def list_signatures() -> list[Path]:
    """Saved signature PNGs, oldest first."""
    return sorted(paths.signatures_dir().glob("*.png"), key=lambda p: (p.stat().st_mtime, p.name))


def save_signature(png: bytes) -> Path:
    p = paths.signatures_dir() / f"{uuid.uuid4().hex}.png"
    p.write_bytes(png)
    return p


def delete_signature(path: str | Path) -> None:
    Path(path).unlink(missing_ok=True)


def image_to_signature(data: bytes, threshold: int = 230) -> bytes:
    """Image file bytes -> PNG with near-white pixels transparent, cropped to the ink."""
    from PIL import Image, ImageChops

    img = Image.open(io.BytesIO(data)).convert("RGBA")
    r, g, b, a = img.split()
    darkest = ImageChops.darker(ImageChops.darker(r, g), b)
    ink = darkest.point(lambda v: 255 if v < threshold else 0)
    img.putalpha(ImageChops.multiply(a, ink))
    box = img.getchannel("A").getbbox()
    if box is None:
        raise CommandError("The image has no visible ink")
    img = img.crop(box)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def png_size(png: bytes) -> tuple[int, int]:
    pix = pymupdf.Pixmap(png)
    return pix.width, pix.height
