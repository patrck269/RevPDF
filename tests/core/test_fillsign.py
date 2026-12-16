import io

import pymupdf
import pytest
from PIL import Image

from revpdf.core.ops import fillsign
from revpdf.core.session import DocumentSession


def _png(w=200, h=100):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for x in range(w // 2):
        for y in range(h // 5):
            img.putpixel((x, y), (255, 0, 0, 255))  # red bar at the top-left
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


@pytest.mark.parametrize("fixture", ["sample_pdf", "rotated_pdf"])
def test_place_signature_upright(request, fixture):
    path = request.getfixturevalue(fixture)
    s = DocumentSession.open(path, lambda: None)
    try:
        page = s.doc[0]
        disp = pymupdf.Rect(100, 100, 300, 200)
        r = disp * page.derotation_matrix
        r.normalize()
        before = len(page.get_image_info())
        s.execute("Sign", lambda d: fillsign.place_signature(d, 0, r, _png()))
        page = s.doc[0]
        infos = page.get_image_info()
        assert len(infos) == before + 1
        bbox = pymupdf.Rect(infos[-1]["bbox"])
        assert abs(bbox.x0 - r.x0) < 1 and abs(bbox.y1 - r.y1) < 1
        pix = page.get_pixmap()
        assert pix.pixel(150, 110) == (255, 0, 0)  # display top-left stays top-left
        assert pix.pixel(250, 180) == (255, 255, 255)
    finally:
        s.close()


@pytest.mark.parametrize("fixture", ["sample_pdf", "rotated_pdf"])
def test_place_text_upright(request, fixture):
    s = DocumentSession.open(request.getfixturevalue(fixture), lambda: None)
    try:
        page = s.doc[0]
        tl = pymupdf.Point(100, 300) * page.derotation_matrix
        s.execute("Text", lambda d: fillsign.place_text(d, 0, tl, "Signed here", 12))
        page = s.doc[0]
        words = [(w[4], pymupdf.Rect(w[:4]) * page.rotation_matrix) for w in page.get_text("words")]
        r = next(r for t, r in words if t == "Signed")
        assert r.width > r.height
        assert abs(r.x0 - 100) < 2 and abs(r.y0 - 300) < 4
    finally:
        s.close()


@pytest.mark.parametrize("kind", fillsign.MARK_KINDS)
def test_place_mark_draws_ink(sample_pdf, kind):
    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        rect = pymupdf.Rect(400, 400, 414, 414)
        s.execute("Mark", lambda d: fillsign.place_mark(d, 0, rect, kind))
        pix = s.doc[0].get_pixmap(clip=rect, dpi=144)
        dark = sum(1 for y in range(pix.height) for x in range(pix.width) if sum(pix.pixel(x, y)[:3]) < 200)
        assert dark > 5
    finally:
        s.close()


def test_image_to_signature_transparent_and_saved(tmp_path):
    img = Image.new("RGB", (100, 60), (250, 250, 250))
    for x in range(20, 80):
        img.putpixel((x, 30), (10, 10, 60))
    b = io.BytesIO()
    img.save(b, "PNG")
    png = fillsign.image_to_signature(b.getvalue())
    out = Image.open(io.BytesIO(png))
    assert out.mode == "RGBA" and out.size == (60, 1)
    p = fillsign.save_signature(png)
    assert p in fillsign.list_signatures()
    fillsign.delete_signature(p)
    assert p not in fillsign.list_signatures()
