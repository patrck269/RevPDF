"""Text blocks: read existing text as rich paragraphs, insert/replace via insert_htmlbox."""
from __future__ import annotations

import html as _html
import math
import os
import re
from dataclasses import dataclass, field
from typing import Literal

import pymupdf

from revpdf.core import geometry
from revpdf.core.fonts import FontIndex, font_index
from revpdf.core.session import ChangeSet, CommandError

Align = Literal["left", "center", "right", "justify"]


@dataclass
class Run:
    text: str
    family: str
    size: float
    color: int
    bold: bool
    italic: bool
    underline: bool = False


@dataclass
class Para:
    runs: list[Run]
    align: Align = "left"
    line_height: float | None = None


@dataclass
class TextBlock:
    pno: int
    rect: pymupdf.Rect  # unrotated PDF space
    paras: list[Para] = field(default_factory=list)
    rotate: int | None = None  # insert_htmlbox rotation; None = upright on screen (page.rotation)

    @property
    def text(self) -> str:
        return "\n".join("".join(r.text for r in p.runs) for p in self.paras)


def _dir_rotation(d) -> int:
    """Line direction (unrotated space) -> insert_htmlbox rotate value (0/90/180/270)."""
    ang = math.degrees(math.atan2(-d[1], d[0]))
    return int(round(ang / 90.0)) * 90 % 360


def _span_run(s: dict) -> Run:
    flags = s.get("flags", 0)
    name = s.get("font", "")
    low = name.lower()
    return Run(
        text=s["text"].replace("\xa0", " "),
        family=name,
        size=round(float(s["size"]), 2),
        color=int(s.get("color", 0)) & 0xFFFFFF,
        bold=bool(flags & pymupdf.TEXT_FONT_BOLD) or "bold" in low or "black" in low,
        italic=bool(flags & pymupdf.TEXT_FONT_ITALIC) or "italic" in low or "oblique" in low,
    )


def _same_style(a: Run, b: Run) -> bool:
    return (a.family, a.size, a.color, a.bold, a.italic, a.underline) == (b.family, b.size, b.color, b.bold, b.italic, b.underline)


def _append(runs: list[Run], r: Run) -> None:
    if runs and _same_style(runs[-1], r):
        runs[-1].text += r.text
    else:
        runs.append(r)


def _line_axis(rot: int, bbox) -> tuple[float, float, float, float]:
    """(start, end, top, bottom) of a line bbox along the text's own axes."""
    x0, y0, x1, y1 = bbox
    if rot == 0:
        return x0, x1, y0, y1
    if rot == 90:
        return -y1, -y0, x0, x1
    if rot == 180:
        return -x1, -x0, -y1, -y0
    return y0, y1, -x1, -x0


def _para_align(axes: list[tuple[float, float, float, float]]) -> Align:
    if len(axes) < 2:
        return "left"
    starts = [a[0] for a in axes]
    ends = [a[1] for a in axes]
    mids = [(a[0] + a[1]) / 2 for a in axes]
    tol = 1.5
    if max(starts) - min(starts) <= tol:
        return "left"
    if max(ends) - min(ends) <= tol:
        return "right"
    if max(mids) - min(mids) <= tol:
        return "center"
    return "left"


def read_blocks(page: pymupdf.Page, pno: int | None = None) -> list[TextBlock]:
    """Text blocks of a page (rect in unrotated space), one Para per line group."""
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    data = page.get_text("dict", flags=flags)
    pno = page.number if pno is None else pno
    out: list[TextBlock] = []
    for b in data["blocks"]:
        if b.get("type", 0) != 0 or not b.get("lines"):
            continue
        lines = [ln for ln in b["lines"] if any(s["text"].strip() for s in ln["spans"])]
        if not lines:
            continue
        rot = _dir_rotation(lines[0]["dir"])
        paras: list[Para] = []
        cur_runs: list[Run] = []
        cur_axes: list[tuple[float, float, float, float]] = []
        prev_bottom = None
        prev_size = 0.0
        baselines: list[float] = []

        def flush():
            if cur_runs:
                lh = None
                if len(baselines) > 1 and prev_size > 0:
                    step = (baselines[-1] - baselines[0]) / (len(baselines) - 1)
                    lh = round(step / prev_size, 3)
                paras.append(Para(cur_runs[:], _para_align(cur_axes), lh))

        for ln in lines:
            spans = [s for s in ln["spans"] if s["text"]]
            size = max(s["size"] for s in spans)
            ax = _line_axis(rot, ln["bbox"])
            if prev_bottom is not None and ax[2] - prev_bottom > 0.6 * max(size, prev_size):
                flush()
                cur_runs, cur_axes, baselines = [], [], []
            elif cur_runs and not cur_runs[-1].text.endswith((" ", "-")):
                _append(cur_runs, Run(" ", **{k: getattr(cur_runs[-1], k) for k in
                                             ("family", "size", "color", "bold", "italic", "underline")}))
            for s in spans:
                _append(cur_runs, _span_run(s))
            cur_axes.append(ax)
            baselines.append(ax[3])
            prev_bottom, prev_size = ax[3], size
        flush()
        out.append(TextBlock(pno, pymupdf.Rect(b["bbox"]), paras, rot))
    return out


def _css_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_html(paras: list[Para], fonts: FontIndex | None = None) -> tuple[str, str, pymupdf.Archive]:
    """HTML + CSS for insert_htmlbox, with @font-face rules for every resolved installed face."""
    fonts = fonts or font_index()
    faces: dict[tuple[str, bool, bool], str] = {}
    dirs: list[str] = []
    parts: list[str] = []
    for p in paras:
        style = f"margin:0;white-space:pre-wrap;text-align:{p.align}"
        if p.line_height:
            style += f";line-height:{p.line_height:g}"
        spans = []
        for r in p.runs:
            flags = (pymupdf.TEXT_FONT_BOLD if r.bold else 0) | (pymupdf.TEXT_FONT_ITALIC if r.italic else 0)
            face = fonts.resolve(r.family, flags)
            if face.path:
                key = (face.css_family, face.bold, face.italic)
                if key not in faces:
                    faces[key] = face.path
                    d = os.path.dirname(face.path)
                    if d not in dirs:
                        dirs.append(d)
                fam = _css_str(face.css_family)
            else:
                fam = face.generic
            css = (f"font-family:{_html.escape(fam, quote=True)};font-size:{r.size:g}pt;color:#{r.color & 0xFFFFFF:06x};"
                   f"font-weight:{'bold' if r.bold else 'normal'};font-style:{'italic' if r.italic else 'normal'}")
            if r.underline:
                css += ";text-decoration:underline"
            text = _html.escape(r.text, quote=False).replace("\n", "<br>")
            spans.append(f'<span style="{css}">{text}</span>')
        parts.append(f'<p style="{style}">{"".join(spans) or "<br>"}</p>')
    rules = []
    for (fam, bold, italic), path in faces.items():
        rules.append(f"@font-face {{font-family: {_css_str(fam)}; src: url({os.path.basename(path)}); "
                     f"font-weight: {'bold' if bold else 'normal'}; font-style: {'italic' if italic else 'normal'};}}")
    arch = pymupdf.Archive()
    for d in dirs:
        arch.add(d)
    return "".join(parts), "\n".join(rules), arch


def _extend_down(page: pymupdf.Page, rect: pymupdf.Rect, rot: int) -> pymupdf.Rect:
    """Grow rect to the page edge in the text's 'down' direction (unrotated space)."""
    bounds = geometry.to_pdf(page, page.rect)
    r = pymupdf.Rect(rect)
    if rot == 0:
        r.y1 = max(r.y1, bounds.y1)
    elif rot == 90:
        r.x1 = max(r.x1, bounds.x1)
    elif rot == 180:
        r.y0 = min(r.y0, bounds.y0)
    else:
        r.x0 = min(r.x0, bounds.x0)
    return r


def _is_empty(block: TextBlock) -> bool:
    return not any(r.text.strip() for p in block.paras for r in p.runs)


# insert_htmlbox lays text out about 1 pt inside its rect; widen symmetrically so a block re-set into
# the bbox read_blocks reported stays on its original lines and position
_HTML_PAD = 1.5


# TrueType fonts embedded by insert_htmlbox map the space glyph to U+00A0 in ToUnicode, so extracted,
# copied and searched text would contain no-break spaces; map those entries back to U+0020
_NBSP_CHAR = re.compile(rb"^(<[0-9A-Fa-f]{4}>)(?: \1)? <00[aA]0>$", re.M)


def _new_type0_fonts(page: pymupdf.Page, known: set[int]) -> list[tuple[int, str]]:
    """(xref, basefont) of Type0 fonts on page whose xref is not in known."""
    return [(f[0], f[3]) for f in page.get_fonts(full=True) if f[0] not in known and f[2] == "Type0"]


def _fix_space_tounicode(doc, fonts: list[tuple[int, str]]) -> None:
    for xref, _name in fonts:
        kind, val = doc.xref_get_key(xref, "ToUnicode")
        if kind != "xref":
            continue
        tu = int(val.split()[0])
        data = doc.xref_stream(tu)
        fixed = _NBSP_CHAR.sub(lambda m: m.group(0)[:-6] + b"<0020>", data)
        if fixed != data:
            doc.update_stream(tu, fixed)


def _font_parts(doc, xref: int) -> tuple[int, int, int] | None:
    """(descendant xref, descriptor xref, font file xref) of a Type0 font."""
    kind, val = doc.xref_get_key(xref, "DescendantFonts")
    if kind != "array":
        return None
    nums = val.strip("[] ").split()
    if not nums:
        return None
    dx = int(nums[0])
    kind, val = doc.xref_get_key(dx, "FontDescriptor")
    if kind != "xref":
        return None
    fd = int(val.split()[0])
    for key in ("FontFile2", "FontFile3", "FontFile"):
        kind, val = doc.xref_get_key(fd, key)
        if kind == "xref":
            return dx, fd, int(val.split()[0])
    return None


def _subset_fonts(page: pymupdf.Page, fonts: list[tuple[int, str]], html: str, css: str,
                  arch: pymupdf.Archive, rect: pymupdf.Rect, rot: int) -> None:
    """insert_htmlbox embeds whole font files (~1 MB each). Lay the same text out in a scratch
    document, subset its fonts there (glyph ids are preserved) and copy the subset programs over
    the fonts just added to this page, so foreign fonts on the page are never touched."""
    if not fonts:
        return
    doc = page.parent
    scratch = pymupdf.open()
    try:
        sp = scratch.new_page(width=max(rect.width, 1.0), height=max(rect.height, 1.0))
        sp.insert_htmlbox(sp.rect, html, css=css, archive=arch, scale_low=1, rotate=rot)  # same box, same glyphs
        scratch.subset_fonts()
        subsets: dict[str, bytes] = {}
        for f in sp.get_fonts(full=True):
            parts = _font_parts(scratch, f[0]) if f[2] == "Type0" else None
            if parts is not None:
                subsets[f[3].split("+", 1)[-1]] = scratch.xref_stream(parts[2])
        for xref, base in fonts:
            data = subsets.get(base.split("+", 1)[-1])
            parts = _font_parts(doc, xref)
            if data is None or parts is None:
                continue
            ff = parts[2]
            doc.update_stream(ff, data)
            if doc.xref_get_key(ff, "Length1")[0] != "null":
                doc.xref_set_key(ff, "Length1", str(len(data)))
    finally:
        scratch.close()


def _insert(page: pymupdf.Page, block: TextBlock) -> None:
    html, css, arch = to_html(block.paras)
    rot = page.rotation if block.rotate is None else block.rotate
    rect = pymupdf.Rect(block.rect) + (-_HTML_PAD, -_HTML_PAD, _HTML_PAD, _HTML_PAD)
    known = {f[0] for f in page.get_fonts(full=True)}
    res = page.insert_htmlbox(rect, html, css=css, archive=arch, scale_low=1, rotate=rot)
    if res[0] == -1:
        rect = _extend_down(page, rect, rot)
        res = page.insert_htmlbox(rect, html, css=css, archive=arch, scale_low=1, rotate=rot)
        if res[0] == -1:
            raise CommandError("Text does not fit on the page")
    fonts = _new_type0_fonts(page, known)
    _fix_space_tounicode(page.parent, fonts)
    _subset_fonts(page, fonts, html, css, arch, rect, rot)


def insert_block(doc, block: TextBlock) -> ChangeSet:
    if not _is_empty(block):
        _insert(doc[block.pno], block)
    return ChangeSet(pages=frozenset({block.pno}))


def replace_block(doc, old_rect: pymupdf.Rect, block: TextBlock) -> ChangeSet:
    """Remove the text inside old_rect (background kept), then set the block; empty block = delete."""
    page = doc[block.pno]
    page.add_redact_annot(pymupdf.Rect(old_rect), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    if not _is_empty(block):
        _insert(page, block)
    return ChangeSet(pages=frozenset({block.pno}))
