import os

import pymupdf
import pytest

from revpdf.core import fonts
from revpdf.core.geometry import to_display, to_pdf
from revpdf.core.ops.text import Para, Run, TextBlock, insert_block, read_blocks, replace_block
from revpdf.core.session import CommandError, DocumentSession


@pytest.fixture
def session(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    yield s
    s.close()


def _ink_bbox(page, thr=128):
    pix = page.get_pixmap(dpi=72, alpha=False)
    s, n = pix.samples, pix.n
    xs, ys = [], []
    for y in range(pix.height):
        o = y * pix.stride
        for x in range(pix.width):
            if s[o + x * n] < thr:
                xs.append(x)
                ys.append(y)
    return pymupdf.Rect(min(xs), min(ys), max(xs) + 1, max(ys) + 1) if xs else None


def _edit_beta(block: TextBlock) -> TextBlock:
    paras = [Para([Run(r.text.replace("beta", "DELTA"), r.family, r.size, r.color, r.bold, r.italic)
                   for r in p.runs], p.align, p.line_height) for p in block.paras]
    return TextBlock(block.pno, pymupdf.Rect(block.rect), paras, block.rotate)


def test_resolve_names():
    assert fonts.resolve("ABCDEF+Arial-BoldMT").css_family == "Arial"
    f = fonts.resolve("TimesNewRomanPS-BoldItalicMT")
    assert (f.css_family, f.bold, f.italic) == ("Times New Roman", True, True)
    assert os.path.basename(f.path).lower() == "timesbi.ttf"
    assert fonts.resolve("Helvetica").css_family == "Arial"
    miss = fonts.resolve("NoSuchFontXYZ", pymupdf.TEXT_FONT_SERIFED)
    assert miss.path is None and miss.generic == "serif"


def test_replace_block_edits_text(session):
    page1_before = session.doc[1].get_text()
    block = read_blocks(session.doc[0])[0]
    assert block.text == "Page 0 alpha beta gamma"
    size = os.path.getsize(session.work)
    session.execute("Edit Text", lambda d: replace_block(d, block.rect, _edit_beta(block)))
    assert os.path.getsize(session.work) - size < 200_000  # subset font, not the whole ~1 MB arial.ttf
    doc = pymupdf.open(session.work)
    try:
        text = doc[0].get_text()
        assert "DELTA" in text and "beta" not in text
        assert "alpha DELTA" in text  # plain spaces, not U+00A0, in the embedded font's ToUnicode
        assert doc[1].get_text() == page1_before
        family = fonts.resolve(block.paras[0].runs[0].family).css_family.replace(" ", "")
        spans = [s for b in doc[0].get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]
                 if "DELTA" in s["text"]]
        assert spans and family in spans[0]["font"]
    finally:
        doc.close()


def test_two_fonts_round_trip(session):
    para = Para([Run("Sans part ", "Arial", 12, 0, False, False), Run("Serif part", "Times New Roman", 12, 0xFF0000, True, False)])
    blk = TextBlock(2, pymupdf.Rect(72, 300, 400, 340), [para])
    session.execute("Add Text", lambda d: insert_block(d, blk))
    assert "Sans part Serif part" in session.doc[2].get_text()
    got = [b for b in read_blocks(session.doc[2]) if "Sans part" in b.text][0]
    runs = got.paras[0].runs
    names = {r.family for r in runs if r.text.strip()}
    assert len(names) == 2
    assert {fonts.resolve(n).css_family for n in names} == {"Arial", "Times New Roman"}
    serif = [r for r in runs if "Serif" in r.text][0]
    assert serif.bold and serif.color == 0xFF0000


def test_overflow_raises_and_leaves_file(session):
    size = os.path.getsize(session.work)
    para = Para([Run("overflow " * 400, "Arial", 48, 0, False, False)])
    blk = TextBlock(0, pymupdf.Rect(72, 700, 200, 720), [para])
    with pytest.raises(CommandError, match="does not fit"):
        session.execute("Add Text", lambda d: insert_block(d, blk))
    assert os.path.getsize(session.work) == size


def test_rotated_edit_is_upright(rotated_pdf):
    s = DocumentSession.open(rotated_pdf, lambda: None)
    try:
        page = s.doc[0]
        assert page.rotation == 90
        block = read_blocks(page)[0]
        assert block.rotate == 0  # existing text runs along the unrotated page
        disp = pymupdf.Rect(100, 100, 400, 140)
        new = _edit_beta(block)
        new.rect = to_pdf(page, disp)
        new.rotate = None  # upright on screen
        s.execute("Edit Text", lambda d: replace_block(d, block.rect, new))
        page = s.doc[0]
        assert "DELTA" in page.get_text() and "beta" not in page.get_text()
        ink = _ink_bbox(page)
        assert ink is not None and ink.width > ink.height
        assert ink in disp + (-4, -4, 4, 4)
        # round trip keeps the on-screen orientation
        again = [b for b in read_blocks(page) if "DELTA" in b.text][0]
        assert again.rotate == 90
        assert abs(to_display(page, again.rect).y0 - disp.y0) < 6
    finally:
        s.close()
