"""Annotation operations. Every op takes unrotated PDF coordinates and returns a ChangeSet.

Annotations are identified by (pno, xref): the session never garbage-collects, so
xrefs are stable across commands. Moves and resizes edit an annotation in place
(rect, vertices, quad points, ink list or callout line), so the xref survives too.
"""
from __future__ import annotations

import io
import os
from dataclasses import asdict, dataclass, fields
from typing import Literal

import pymupdf

from revpdf.core.session import ChangeSet, CommandError

mupdf = pymupdf.mupdf

STAMPS: list[tuple[int, str]] = [
    (pymupdf.STAMP_Approved, "Approved"),
    (pymupdf.STAMP_AsIs, "As Is"),
    (pymupdf.STAMP_Confidential, "Confidential"),
    (pymupdf.STAMP_Departmental, "Departmental"),
    (pymupdf.STAMP_Experimental, "Experimental"),
    (pymupdf.STAMP_Expired, "Expired"),
    (pymupdf.STAMP_Final, "Final"),
    (pymupdf.STAMP_ForComment, "For Comment"),
    (pymupdf.STAMP_ForPublicRelease, "For Public Release"),
    (pymupdf.STAMP_NotApproved, "Not Approved"),
    (pymupdf.STAMP_NotForPublicRelease, "Not For Public Release"),
    (pymupdf.STAMP_Sold, "Sold"),
    (pymupdf.STAMP_TopSecret, "Top Secret"),
    (pymupdf.STAMP_Draft, "Draft"),
]

# annotation types that are not comments
_EXCLUDED = {"Link", "Widget", "Popup"}
# types whose geometry lives in /Vertices, /L, /QuadPoints or /InkList
_VERTEX_TYPES = {"Line", "Polygon", "PolyLine", "Ink", "Highlight", "Underline", "StrikeOut", "Squiggly"}
_MARKUP_TYPES = {"Highlight", "Underline", "StrikeOut", "Squiggly"}
_FILL_TYPES = {"Square", "Circle", "Polygon", "Line", "PolyLine"}
_BORDER_TYPES = {"Square", "Circle", "Polygon", "PolyLine", "Line", "Ink"}
_LINE_END_TYPES = {"Line", "PolyLine"}


@dataclass
class Style:
    stroke: tuple | None = (1, 0, 0)
    fill: tuple | None = None
    opacity: float = 1.0
    width: float = 1.0
    dashes: tuple = ()
    line_ends: tuple[int, int] = (0, 0)
    fontsize: float = 11
    fontname: str = "helv"
    text_color: tuple = (0, 0, 0)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None, base: "Style | None" = None) -> "Style":
        out = Style(**asdict(base)) if base is not None else Style()
        if not d:
            return out
        for f in fields(cls):
            if f.name not in d:
                continue
            v = d[f.name]
            if isinstance(v, list):
                v = tuple(v)
            setattr(out, f.name, v)
        return out


@dataclass
class AnnotInfo:
    pno: int
    xref: int
    type: str          # PDF subtype name, e.g. "Highlight"
    rect: pymupdf.Rect  # unrotated PDF space
    author: str
    contents: str
    mod_date: str      # raw PDF date string
    subtype: str = ""  # /IT intent, e.g. "FreeTextCallout"
    cloud: bool = False
    box: pymupdf.Rect | None = None  # FreeText: the text box (update_annot(rect=) target); else == rect


def _now() -> str:
    return pymupdf.get_pdf_now()


def _cs(pno: int) -> ChangeSet:
    return ChangeSet(pages=frozenset({pno}), annots=True)


def _color(c) -> list | None:
    return list(c) if c else None


def _type(annot) -> str:
    return annot.type[1]


def _rd(annot) -> tuple[float, float, float, float]:
    """/RD differences between /Rect and the drawn box as (left, top, right, bottom) in page space.

    MuPDF reads /RD like a PDF rect (y up): [left, bottom, right, top].
    """
    o = mupdf.pdf_dict_get(mupdf.pdf_annot_obj(annot.this), pymupdf.PDF_NAME("RD"))
    if not o.m_internal or not mupdf.pdf_is_array(o) or mupdf.pdf_array_len(o) != 4:
        return (0.0, 0.0, 0.0, 0.0)
    left, bottom, right, top = (mupdf.pdf_to_real(mupdf.pdf_array_get(o, i)) for i in range(4))
    return left, top, right, bottom


def _callout(annot) -> list[pymupdf.Point]:
    """A callout's line points, [] for other FreeTexts (MuPDF writes a meaningless /CL on those)."""
    if intent(annot) != "FreeTextCallout":
        return []
    return [pymupdf.Point(p) for p in annot.vertices]


def _box(annot) -> pymupdf.Rect:
    """The rect MuPDF's set_rect expects: /Rect minus /RD (a FreeText's text box)."""
    l, t, r, b = _rd(annot)
    rect = annot.rect
    return pymupdf.Rect(rect.x0 + l, rect.y0 + t, rect.x1 - r, rect.y1 - b)


def _set_outer_rect(annot, outer: pymupdf.Rect) -> None:
    """Make the annotation's /Rect equal `outer` (set_rect adds /RD to its argument)."""
    l, t, r, b = _rd(annot)
    annot.set_rect(pymupdf.Rect(outer.x0 + l, outer.y0 + t, outer.x1 - r, outer.y1 - b))


def find_annot(page: pymupdf.Page, xref: int):
    annot = page.load_annot(xref)
    if annot is None:
        raise CommandError("The annotation no longer exists")
    return annot


def _apply_style(annot, style: Style, *, cloud: bool | None = None) -> None:
    """Colors, opacity, border and line ends for every type except FreeText."""
    t = _type(annot)
    stroke = _color(style.stroke)
    if t in _FILL_TYPES:
        annot.set_colors(stroke=stroke or [], fill=_color(style.fill) or [])
    elif t not in ("FreeText", "Stamp", "Redact"):
        annot.set_colors(stroke=stroke or [])
    annot.set_opacity(style.opacity)
    if t in _BORDER_TYPES:
        width = style.width if stroke else 0
        if cloud is None:
            cloud = annot.border.get("clouds", -1) > 0
        annot.set_border(width=width, dashes=list(style.dashes) if style.dashes else [],
                         clouds=2 if cloud and t == "Polygon" else 0)
    if t in _LINE_END_TYPES:
        annot.set_line_ends(int(style.line_ends[0]), int(style.line_ends[1]))


def _finish(annot, author: str | None, contents: str | None) -> None:
    """Author, contents (None = keep; "" clears) and modification date."""
    a = annot.this
    if contents is not None:
        mupdf.pdf_set_annot_contents(a, contents)
    if mupdf.pdf_annot_has_author(a):
        if author is not None:
            mupdf.pdf_set_annot_author(a, author)
        mupdf.pdf_dict_put_text_string(mupdf.pdf_annot_obj(a), pymupdf.PDF_NAME("M"), _now())


# ---------------------------------------------------------------------------- creation
def add_markup(doc, pno, kind: Literal["highlight", "underline", "strikeout", "squiggly"], quads, style: Style,
               author: str, contents: str = "") -> ChangeSet:
    if not quads:
        raise CommandError("Nothing is selected")
    page = doc[pno]
    quads = [pymupdf.Quad(q) if not isinstance(q, pymupdf.Quad) else q for q in quads]
    make = {
        "highlight": page.add_highlight_annot,
        "underline": page.add_underline_annot,
        "strikeout": page.add_strikeout_annot,
        "squiggly": page.add_squiggly_annot,
    }[kind]
    annot = make(quads=quads)
    _apply_style(annot, style)
    _finish(annot, author, contents)
    annot.update()
    return _cs(pno)


def add_note(doc, pno, point, contents: str, style: Style, author: str) -> ChangeSet:
    page = doc[pno]
    annot = page.add_text_annot(pymupdf.Point(point), contents, icon="Note")
    _apply_style(annot, style)
    _finish(annot, author, contents)
    annot.update()
    return _cs(pno)


def add_freetext(doc, pno, rect, text: str, style: Style, author: str, *, callout: list | None = None,
                 border: bool = True) -> ChangeSet:
    """Text box (border), typewriter (border=False, no fill) or callout (callout = [tip, ..., box point])."""
    page = doc[pno]
    rect = pymupdf.Rect(rect)
    kw = {}
    if callout:
        kw["callout"] = [tuple(pymupdf.Point(p)) for p in callout]
        kw["line_end"] = int(style.line_ends[1]) or pymupdf.PDF_ANNOT_LE_OPEN_ARROW
    annot = page.add_freetext_annot(
        rect, text, fontsize=style.fontsize, fontname=style.fontname, text_color=list(style.text_color),
        fill_color=_color(style.fill), border_width=style.width if border else 0,
        dashes=list(style.dashes) if (border and style.dashes) else None, opacity=style.opacity,
        rotate=page.rotation, **kw)
    annot.set_rect(rect)  # creation pads the box by half the border; keep the requested box
    _finish(annot, author, text)
    annot.update()
    return _cs(pno)


def add_shape(doc, pno, kind: Literal["line", "arrow", "rect", "ellipse", "polygon", "polyline", "cloud"], points,
              style: Style, author: str) -> ChangeSet:
    page = doc[pno]
    pts = [pymupdf.Point(p) for p in points]
    if kind in ("line", "arrow"):
        if len(pts) != 2:
            raise CommandError("A line needs two points")
        annot = page.add_line_annot(pts[0], pts[1])
        if kind == "arrow" and not any(style.line_ends):
            style = Style.from_dict({"line_ends": (pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)},
                                    base=style)
    elif kind in ("rect", "ellipse"):
        if len(pts) != 2:
            raise CommandError("A shape needs two corner points")
        r = pymupdf.Rect(pts[0], pts[1])
        r.normalize()
        if r.is_empty:
            raise CommandError("The shape is too small")
        annot = page.add_rect_annot(r) if kind == "rect" else page.add_circle_annot(r)
        _apply_style(annot, style)
        annot.update()
        _set_outer_rect(annot, r)  # the drawn bounds equal the dragged rect
    elif kind in ("polygon", "cloud"):
        if len(pts) < 3:
            raise CommandError("A polygon needs at least three points")
        annot = page.add_polygon_annot(pts)
    elif kind == "polyline":
        if len(pts) < 2:
            raise CommandError("A polyline needs at least two points")
        annot = page.add_polyline_annot(pts)
    else:
        raise CommandError(f"Unknown shape {kind}")
    _apply_style(annot, style, cloud=kind == "cloud")
    _finish(annot, author, "")
    annot.update()
    return _cs(pno)


def add_ink(doc, pno, strokes: list[list], style: Style, author: str) -> ChangeSet:
    strokes = [[tuple(pymupdf.Point(p)) for p in s] for s in strokes if len(s) >= 2]
    if not strokes:
        raise CommandError("Nothing was drawn")
    page = doc[pno]
    annot = page.add_ink_annot(strokes)
    _apply_style(annot, style)
    _finish(annot, author, "")
    annot.update()
    return _cs(pno)


def stamp_name(stamp: int) -> str:
    return dict(STAMPS).get(stamp, "Stamp")


def _rotated_png(data: bytes, rotation: int) -> bytes:
    """Counter-rotate an image so it shows upright on a page with /Rotate = rotation."""
    from PIL import Image

    im = Image.open(io.BytesIO(data))
    im = im.convert("RGBA").rotate(rotation, expand=True)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _standard_stamp_png(stamp: int) -> bytes:
    tmp = pymupdf.open()
    try:
        page = tmp.new_page(width=150, height=50)
        a = page.add_stamp_annot(page.rect, stamp=stamp)
        a.update()
        return page.get_pixmap(dpi=288, alpha=True, clip=a.rect).tobytes("png")
    finally:
        tmp.close()


def add_stamp(doc, pno, rect, stamp: int | bytes, author: str) -> ChangeSet:
    """int = pymupdf.STAMP_*; bytes = image data. Upright on rotated pages."""
    page = doc[pno]
    rect = pymupdf.Rect(rect)
    rot = page.rotation
    if isinstance(stamp, int):
        name = stamp_name(stamp)
        if rot:
            annot = page.add_stamp_annot(rect, stamp=pymupdf.Pixmap(_rotated_png(_standard_stamp_png(stamp), rot)))
        else:
            annot = page.add_stamp_annot(rect, stamp=stamp)
    else:
        name = "Image stamp"
        data = _rotated_png(stamp, rot) if rot else stamp
        annot = page.add_stamp_annot(rect, stamp=pymupdf.Pixmap(data))
    _finish(annot, author, name)
    annot.update()
    return _cs(pno)


def add_caret(doc, pno, point, style: Style, author: str) -> ChangeSet:
    page = doc[pno]
    annot = page.add_caret_annot(pymupdf.Point(point))
    _apply_style(annot, style)
    _finish(annot, author, "")
    annot.update()
    return _cs(pno)


def add_file_attachment(doc, pno, point, path: str, author: str) -> ChangeSet:
    with open(path, "rb") as f:
        data = f.read()
    name = os.path.basename(path)
    page = doc[pno]
    annot = page.add_file_annot(pymupdf.Point(point), data, name, ufilename=name, desc=name, icon="PushPin")
    _finish(annot, author, name)
    annot.update()
    return _cs(pno)


# ---------------------------------------------------------------------------- editing
def _transform_geometry(annot, m: pymupdf.Matrix) -> None:
    """Apply an affine matrix to the annotation's geometry in place (keeps the xref)."""
    t = _type(annot)
    a = annot.this
    fm = mupdf.FzMatrix(m.a, m.b, m.c, m.d, m.e, m.f)
    if t == "Line":
        p0, p1 = (pymupdf.Point(p) * m for p in annot.vertices[:2])
        mupdf.pdf_set_annot_line(a, mupdf.FzPoint(p0.x, p0.y), mupdf.FzPoint(p1.x, p1.y))
    elif t in ("Polygon", "PolyLine"):
        pts = [pymupdf.Point(p) * m for p in annot.vertices]
        mupdf.pdf_clear_annot_vertices(a)
        for p in pts:
            mupdf.pdf_add_annot_vertex(a, mupdf.FzPoint(p.x, p.y))
    elif t == "Ink":
        strokes = [[pymupdf.Point(p) * m for p in s] for s in annot.vertices]
        mupdf.pdf_clear_annot_ink_list(a)
        for s in strokes:
            mupdf.pdf_add_annot_ink_list_stroke(a)
            for p in s:
                mupdf.pdf_add_annot_ink_list_stroke_vertex(a, mupdf.FzPoint(p.x, p.y))
    elif t in _MARKUP_TYPES:
        quads = [mupdf.pdf_annot_quad_point(a, i) for i in range(mupdf.pdf_annot_quad_point_count(a))]
        mupdf.pdf_clear_annot_quad_points(a)
        for q in quads:
            mupdf.pdf_add_annot_quad_point(a, mupdf.fz_transform_quad(q, fm))
    elif t == "FreeText":
        callout = _callout(annot)
        r = _box(annot) * m
        r.normalize()
        annot.set_rect(r)
        if callout:
            pts = tuple(tuple(pymupdf.Point(p) * m) for p in callout)
            pymupdf.extra.JM_set_annot_callout_line(a, pts, len(pts))
    else:
        r = annot.rect * m
        r.normalize()
        _set_outer_rect(annot, r)


def _rect_matrix(old: pymupdf.Rect, new: pymupdf.Rect) -> pymupdf.Matrix:
    sx = new.width / old.width if old.width else 1.0
    sy = new.height / old.height if old.height else 1.0
    return pymupdf.Matrix(sx, 0, 0, sy, new.x0 - old.x0 * sx, new.y0 - old.y0 * sy)


def _set_freetext_style(annot, style: Style) -> None:
    obj = mupdf.pdf_annot_obj(annot.this)
    if style.fill:
        mupdf.pdf_set_annot_color(annot.this, list(style.fill))
    else:
        mupdf.pdf_dict_del(obj, pymupdf.PDF_NAME("C"))
    annot.set_opacity(style.opacity)
    w = annot.border.get("width", 0) or 0
    if w > 0:  # typewriters keep no border
        annot.set_border(width=style.width, dashes=list(style.dashes) if style.dashes else [])
    if _callout(annot):
        mupdf.pdf_set_annot_callout_style(annot.this, int(style.line_ends[1]) or pymupdf.PDF_ANNOT_LE_OPEN_ARROW)


def update_annot(doc, pno, xref, *, rect=None, style: Style | None = None, contents: str | None = None,
                 author: str | None = None) -> ChangeSet:
    page = doc[pno]
    annot = find_annot(page, xref)
    t = _type(annot)
    if rect is not None:
        new = pymupdf.Rect(rect)
        new.normalize()
        if new.is_empty:
            raise CommandError("The annotation is too small")
        if t in _VERTEX_TYPES:
            _transform_geometry(annot, _rect_matrix(annot.rect, new))
        elif t == "FreeText":
            # `rect` is the text box; a callout keeps its tip, its box end follows the box
            pts = _callout(annot)
            old = _box(annot)
            annot.set_rect(new)
            if pts:
                pts[-1] = pts[-1] * _rect_matrix(old, new)
                pymupdf.extra.JM_set_annot_callout_line(annot.this, tuple(tuple(p) for p in pts), len(pts))
        else:
            _set_outer_rect(annot, new)
    upd = {}
    if style is not None:
        if t == "FreeText":
            _set_freetext_style(annot, style)
            upd = {"fontsize": style.fontsize, "text_color": list(style.text_color)}
        else:
            _apply_style(annot, style)
    _finish(annot, author, contents)
    annot.update(**upd)
    return _cs(pno)


def move_annot(doc, pno, xref, dx: float, dy: float) -> ChangeSet:
    page = doc[pno]
    annot = find_annot(page, xref)
    _transform_geometry(annot, pymupdf.Matrix(1, 0, 0, 1, dx, dy))
    _finish(annot, None, None)
    annot.update()
    return _cs(pno)


def delete_annot(doc, pno, xref) -> ChangeSet:
    page = doc[pno]
    page.delete_annot(find_annot(page, xref))
    return _cs(pno)


def flatten(doc) -> ChangeSet:
    doc.bake(annots=True, widgets=False)
    return ChangeSet(pages=None, annots=True)


# ---------------------------------------------------------------------------- queries
def intent(annot) -> str:
    """The /IT entry (e.g. "FreeTextCallout"), "" when absent."""
    o = mupdf.pdf_dict_gets(mupdf.pdf_annot_obj(annot.this), "IT")
    return mupdf.pdf_to_name(o) if o.m_internal and mupdf.pdf_is_name(o) else ""


def _info(pno: int, annot) -> AnnotInfo:
    info = annot.info
    return AnnotInfo(pno=pno, xref=annot.xref, type=annot.type[1], rect=pymupdf.Rect(annot.rect),
                     author=info.get("title", "") or "", contents=info.get("content", "") or "",
                     mod_date=info.get("modDate", "") or "", subtype=intent(annot),
                     cloud=(annot.border or {}).get("clouds", -1) > 0,
                     box=_box(annot) if annot.type[1] == "FreeText" else pymupdf.Rect(annot.rect))


def list_annots(doc, pno) -> list[AnnotInfo]:
    """Comments of a page in z-order (bottom first); excludes Link, Widget and Popup."""
    page = doc[pno]
    return [_info(pno, a) for a in page.annots() if a.type[1] not in _EXCLUDED]


def get_annot(doc, pno, xref) -> AnnotInfo:
    page = doc[pno]
    return _info(pno, find_annot(page, xref))


def read_style(doc, pno, xref) -> Style:
    page = doc[pno]
    annot = find_annot(page, xref)
    t = _type(annot)
    colors = annot.colors or {}
    border = annot.border or {}
    s = Style()
    if t == "FreeText":
        tcol, fname, fsize = pymupdf.TOOLS._parse_da(annot)
        s.text_color = tuple(tcol) if tcol else (0, 0, 0)
        s.fontsize = fsize or 11
        s.fontname = (fname or "helv").lower()
        s.fill = tuple(colors["stroke"]) if colors.get("stroke") else None  # MuPDF reports /C as stroke
        s.stroke = s.text_color
    else:
        s.stroke = tuple(colors["stroke"]) if colors.get("stroke") else None
        s.fill = tuple(colors["fill"]) if colors.get("fill") else None
    s.opacity = annot.opacity if annot.opacity is not None and annot.opacity >= 0 else 1.0
    w = border.get("width", -1)
    s.width = w if w is not None and w >= 0 else 1.0
    s.dashes = tuple(border.get("dashes") or ())
    le = annot.line_ends
    s.line_ends = (int(le[0]), int(le[1])) if le else (0, 0)
    return s


def annot_kind(info: AnnotInfo, style: Style | None = None) -> str:
    """Comment tool name that creates an annotation like this one (default-style key)."""
    t = info.type
    if t == "FreeText":
        if info.subtype == "FreeTextCallout":
            return "callout"
        if info.subtype == "FreeTextTypeWriter" or (style is not None and style.fill is None and style.width == 0):
            return "typewriter"
        return "textbox"
    if t == "Line":
        return "arrow" if style is not None and any(style.line_ends) else "line"
    return {
        "Highlight": "highlight", "Underline": "underline", "StrikeOut": "strikeout", "Squiggly": "squiggly",
        "Square": "rect", "Circle": "ellipse", "Polygon": "cloud" if info.cloud else "polygon",
        "PolyLine": "polyline", "Ink": "ink",
        "Text": "note", "Caret": "caret", "FileAttachment": "attach", "Stamp": "stamp",
    }.get(t, t.lower())


def annot_at(doc, pno, point) -> AnnotInfo | None:
    """Top-most comment whose rect contains the point (unrotated PDF space)."""
    p = pymupdf.Point(point)
    hits = [i for i in list_annots(doc, pno) if p in i.rect]
    return hits[-1] if hits else None
