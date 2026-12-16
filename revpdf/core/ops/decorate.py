"""Page decorations written as page content: header/footer, watermark, background, Bates numbers.

Positions are computed in display space (the page as shown) and mapped with core.geometry,
so decorations are upright on rotated pages. There is no "remove" command (undo only).
"""
from __future__ import annotations

import datetime
import io
import os
from typing import Literal

import pymupdf

from revpdf.core import geometry
from revpdf.core.session import ChangeSet

_ARIAL = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf")
_font_cache: dict[str, pymupdf.Font] = {}


def _font(text: str) -> tuple[str, str | None, pymupdf.Font]:
    """(fontname, fontfile, Font) able to show text: Helvetica for Latin-1, else Arial."""
    if all(ord(c) <= 0xFF for c in text) or not os.path.exists(_ARIAL):
        key, name, file = "helv", "helv", None
    else:
        key, name, file = "arial", "rvarial", _ARIAL
    f = _font_cache.get(key)
    if f is None:
        f = _font_cache[key] = pymupdf.Font(fontfile=file) if file else pymupdf.Font("helv")
    return name, file, f


def _text(page: pymupdf.Page, pt_display: pymupdf.Point, text: str, fontsize: float, color, *,
          opacity: float = 1.0, morph_deg: float = 0.0, pivot_display: pymupdf.Point | None = None,
          overlay: bool = True) -> None:
    name, file, _f = _font(text)
    kw = dict(fontsize=fontsize, fontname=name, color=color, rotate=page.rotation, fill_opacity=opacity,
              stroke_opacity=opacity, overlay=overlay)
    if file:
        kw["fontfile"] = file
    if morph_deg:
        kw["morph"] = (geometry.to_pdf(page, pivot_display), pymupdf.Matrix(morph_deg))
    page.insert_text(geometry.to_pdf(page, pt_display), text, **kw)


def text_width(text: str, fontsize: float) -> float:
    return _font(text)[2].text_length(text, fontsize)


def expand_tokens(s: str, *, page: int, pages: int, file: str, date: str) -> str:
    return s.replace("{page}", str(page)).replace("{pages}", str(pages)).replace("{file}", file).replace("{date}", date)


def _today() -> str:
    d = datetime.date.today()
    return f"{d.month}/{d.day}/{d.year}"


def header_footer(doc, pnos, *, left: str = "", center: str = "", right: str = "", footer_left: str = "",
                  footer_center: str = "", footer_right: str = "", fontsize: float = 9, color=(0, 0, 0),
                  margin: float = 36, file_name: str | None = None, page_offset: int = 0,
                  total_pages: int | None = None) -> ChangeSet:
    """Tokens: {page} (1-based), {pages}, {date}, {file}. margin = distance from the page edge to the text.

    page_offset/total_pages let a one-page preview copy show the numbers of the real page.
    """
    file = file_name if file_name is not None else os.path.basename(doc.name or "")
    date = _today()
    total = total_pages if total_pages is not None else doc.page_count
    pnos = sorted(set(pnos))
    for p in pnos:
        page = doc[p]
        w, h = page.rect.width, page.rect.height
        top = margin + fontsize * 0.8
        bottom = h - margin - fontsize * 0.22
        for s, slot, y in ((left, "l", top), (center, "c", top), (right, "r", top),
                           (footer_left, "l", bottom), (footer_center, "c", bottom), (footer_right, "r", bottom)):
            if not s:
                continue
            t = expand_tokens(s, page=p + 1 + page_offset, pages=total, file=file, date=date)
            tw = text_width(t, fontsize)
            x = margin if slot == "l" else (w - tw) / 2 if slot == "c" else w - margin - tw
            _text(page, pymupdf.Point(x, y), t, fontsize, color)
    return ChangeSet(pages=frozenset(pnos))


def _image_bytes(image) -> bytes:
    if isinstance(image, (bytes, bytearray)):
        return bytes(image)
    with open(image, "rb") as f:
        return f.read()


def _prepared_image(image, opacity: float, angle: float):
    """PIL RGBA image with alpha scaled by opacity, rotated counter-clockwise by angle (canvas expanded)."""
    from PIL import Image

    im = Image.open(io.BytesIO(_image_bytes(image))).convert("RGBA")
    if opacity < 1:
        a = im.getchannel("A").point(lambda v: int(v * max(0.0, opacity)))
        im.putalpha(a)
    if angle % 360:
        im = im.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
    return im


def _png(im) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def watermark(doc, pnos, *, text: str | None = None, image=None, fontsize: float = 60, color=(0.8, 0.8, 0.8),
              opacity: float = 0.3, rotate: float = 45, overlay: bool = True, scale: float = 0.5) -> ChangeSet:
    """Centered text or image; rotate = degrees counter-clockwise on screen; scale = image width / page width."""
    pnos = sorted(set(pnos))
    png = None
    im_size = (1, 1)
    if image is not None:
        im = _prepared_image(image, opacity, rotate)
        im_size = im.size
        png = _png(im)
    for p in pnos:
        page = doc[p]
        w, h = page.rect.width, page.rect.height
        c = pymupdf.Point(w / 2, h / 2)
        if png is not None:
            iw = w * scale
            ih = iw * im_size[1] / im_size[0]
            disp = pymupdf.Rect(c.x - iw / 2, c.y - ih / 2, c.x + iw / 2, c.y + ih / 2)
            page.insert_image(geometry.to_pdf(page, disp), stream=png, rotate=page.rotation,
                              keep_proportion=False, overlay=overlay)
        if text:
            lines = text.split("\n")
            lh = fontsize * 1.2
            y0 = c.y - lh * (len(lines) - 1) / 2 + fontsize * 0.35
            for i, ln in enumerate(lines):
                if not ln:
                    continue
                tw = text_width(ln, fontsize)
                _text(page, pymupdf.Point(c.x - tw / 2, y0 + i * lh), ln, fontsize, color, opacity=opacity,
                      morph_deg=rotate, pivot_display=c, overlay=overlay)
    return ChangeSet(pages=frozenset(pnos))


def background(doc, pnos, *, color=None, image=None) -> ChangeSet:
    """Fill the page behind its content with a color and/or an image (scaled to fit, centered)."""
    pnos = sorted(set(pnos))
    png = _png(_prepared_image(image, 1.0, 0)) if image is not None else None
    for p in pnos:
        page = doc[p]
        full = geometry.to_pdf(page, page.rect)
        if color is not None:
            page.draw_rect(full, color=None, fill=color, width=0, overlay=False)
        if png is not None:
            page.insert_image(full, stream=png, rotate=page.rotation, keep_proportion=True, overlay=False)
    return ChangeSet(pages=frozenset(pnos))


Position = Literal["bl", "bc", "br", "tl", "tc", "tr"]


def bates_label(prefix: str, number: int, digits: int, suffix: str) -> str:
    return f"{prefix}{number:0{max(1, digits)}d}{suffix}"


def bates(doc, *, prefix: str = "", start: int = 1, digits: int = 6, suffix: str = "", position: Position = "br",
          fontsize: float = 9, color=(0, 0, 0), margin: float = 36, pnos=None) -> ChangeSet:
    pnos = sorted(set(pnos)) if pnos is not None else list(range(doc.page_count))
    for i, p in enumerate(pnos):
        page = doc[p]
        w, h = page.rect.width, page.rect.height
        t = bates_label(prefix, start + i, digits, suffix)
        tw = text_width(t, fontsize)
        y = margin + fontsize * 0.8 if position[0] == "t" else h - margin - fontsize * 0.22
        x = margin if position[1] == "l" else (w - tw) / 2 if position[1] == "c" else w - margin - tw
        _text(page, pymupdf.Point(x, y), t, fontsize, color)
    return ChangeSet(pages=frozenset(pnos))
