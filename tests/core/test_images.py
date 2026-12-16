import pymupdf
import pytest

from revpdf.core.ops import images
from revpdf.core.session import DocumentSession


@pytest.fixture
def session(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    yield s
    s.close()


def _image_xrefs(doc):
    return [x for x in range(1, doc.xref_length()) if doc.xref_get_key(x, "Subtype")[1] == "/Image"]


def _lum(page, pt):
    pix = page.get_pixmap(dpi=72, alpha=False)
    return pix.pixel(int(pt.x), int(pt.y))[0]


def test_transform_image_moves_square(session):
    info = images.list_images(session.doc[1])
    assert len(info) == 1 and info[0].rect == pymupdf.Rect(100, 300, 200, 400) and info[0].rotation == 0
    xref = info[0].xref
    n_images = len(_image_xrefs(session.doc))
    new = pymupdf.Rect(300, 500, 400, 600)
    session.execute("Move Image", lambda d: images.transform_image(d, 1, xref, info[0].rect, new))
    page = session.doc[1]
    after = images.list_images(page)
    assert [(i.xref, i.rect) for i in after] == [(xref, new)]
    assert _lum(page, pymupdf.Point(150, 350)) > 200
    assert _lum(page, pymupdf.Point(350, 550)) < 50
    assert len(_image_xrefs(session.doc)) == n_images
    assert "Page 1 alpha beta gamma" in page.get_text()


def test_rotate_remove_extract_add(session, tmp_path):
    xref = images.list_images(session.doc[1])[0].xref
    r = pymupdf.Rect(100, 300, 200, 400)
    session.execute("Rotate", lambda d: images.transform_image(d, 1, xref, r, r, rotate=270))
    assert images.list_images(session.doc[1])[0].rotation == 270
    data, ext = images.extract_image(session.doc, xref)
    assert ext == "png" and data
    session.execute("Delete Image", lambda d: images.remove_image(d, 1, r))
    assert images.list_images(session.doc[1]) == []
    p = tmp_path / "x.png"
    p.write_bytes(data)
    session.execute("Add Image", lambda d: images.add_image(d, 0, pymupdf.Rect(50, 500, 150, 600), str(p)))
    assert [i.rect for i in images.list_images(session.doc[0])] == [pymupdf.Rect(50, 500, 150, 600)]
    session.undo()
    assert images.list_images(session.doc[0]) == []
