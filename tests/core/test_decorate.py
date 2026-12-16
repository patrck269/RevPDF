import pytest

from revpdf.core.ops import decorate
from revpdf.core.session import DocumentSession


@pytest.fixture
def session(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    yield s
    s.close()


def test_bates_numbers_each_page(session):
    session.execute("Bates", lambda d: decorate.bates(d, prefix="ABC", start=1, digits=6, position="br"))
    for i, page in enumerate(session.doc):
        hits = page.search_for(f"ABC{i + 1:06d}")
        assert hits, i
        r = hits[0]
        assert r.x1 <= page.rect.width - 30 and r.y1 > page.rect.height - 60


def test_header_footer_tokens_and_rotation(rotated_pdf):
    s = DocumentSession.open(rotated_pdf, lambda: None)
    try:
        s.execute("HF", lambda d: decorate.header_footer(d, range(3), center="{file}", footer_right="Page {page} of {pages}",
                                                     file_name="report.pdf"))
        for i, page in enumerate(s.doc):
            assert "report.pdf" in page.get_text()
            hit = page.search_for(f"Page {i + 1} of 3")[0]
            disp = hit * page.rotation_matrix
            disp.normalize()
            assert disp.width > disp.height  # upright on screen, also on the rotated page 0
            assert disp.y0 > page.rect.height - 60 and disp.x1 > page.rect.width - 150
    finally:
        s.close()


def test_watermark_and_background(session):
    session.execute("WM", lambda d: decorate.watermark(d, [0], text="DRAFT", color=(1, 0, 0), opacity=0.5))
    page = session.doc[0]
    assert "DRAFT" in page.get_text()
    session.execute("BG", lambda d: decorate.background(d, [2], color=(0, 0, 1)))
    pix = session.doc[2].get_pixmap(dpi=36, alpha=False)
    assert pix.pixel(5, 5) == (0, 0, 255)
    assert "Page 2" in session.doc[2].get_text()  # content stays on top
