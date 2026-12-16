import pymupdf
import pytest

from revpdf.core.geometry import to_display, to_pdf
from revpdf.core.ops import pages
from revpdf.core.session import CommandError, DocumentSession


@pytest.fixture
def session(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    yield s
    s.close()


def texts(doc):
    return [p.get_text().split()[1] for p in doc]


def test_rotate_delete_move_duplicate_reverse(session):
    session.execute("rot", lambda d: pages.rotate(d, [0, 2], 90))
    assert [p.rotation for p in session.doc] == [90, 0, 90]
    session.execute("move", lambda d: pages.move(d, [2], 0))
    assert texts(session.doc) == ["2", "0", "1"]
    session.execute("dup", lambda d: pages.duplicate(d, [1]))
    assert texts(session.doc) == ["2", "0", "0", "1"]
    session.execute("rev", pages.reverse)
    assert texts(session.doc) == ["1", "0", "0", "2"]
    session.execute("del", lambda d: pages.delete(d, [1, 2]))
    assert texts(session.doc) == ["1", "2"]
    with pytest.raises(CommandError, match="at least one page"):
        session.execute("del all", lambda d: pages.delete(d, [0, 1]))


def test_insert_blank_and_file(session, sample_pdf):
    session.execute("blank", lambda d: pages.insert_blank(d, 1, 595, 842, count=2))
    assert session.doc.page_count == 5
    assert session.doc[1].rect.width == 595
    session.execute("file", lambda d: pages.insert_file(d, sample_pdf, 5, from_page=1, to_page=2))
    assert session.doc.page_count == 7
    assert [session.doc[i].get_text().split()[1] for i in (5, 6)] == ["1", "2"]


def test_replace(session, tmp_path):
    other = tmp_path / "o.pdf"
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "Other X")
    d.save(other)
    d.close()
    session.execute("rep", lambda d: pages.replace(d, [1], str(other)))
    assert texts(session.doc) == ["0", "X", "2"]


def test_extract_and_split(session):
    data = pages.extract(session.doc, pages.parse_ranges("2-3", 3))
    d = pymupdf.open(stream=data)
    assert d.page_count == 2 and "Page 1" in d[0].get_text() and "Page 2" in d[1].get_text()
    parts = pages.split(session.doc, "count", count=1, stem="s")
    assert [n for n, _ in parts] == ["s_001.pdf", "s_002.pdf", "s_003.pdf"]


def test_split_bookmarks(session):
    session.execute("toc", lambda d: (d.set_toc([[1, "Intro: a/b", 1], [1, "Rest", 2]]), None)[1])
    parts = pages.split(session.doc, "bookmarks")
    assert [n for n, _ in parts] == ["Intro_ a_b.pdf", "Rest.pdf"]
    assert pymupdf.open(stream=parts[1][1]).page_count == 2


def test_parse_ranges():
    assert pages.parse_ranges("1-3,7,10-", 12) == [0, 1, 2, 6, 9, 10, 11]
    for bad in ("", "0", "5-2", "x", "1-20"):
        with pytest.raises(ValueError):
            pages.parse_ranges(bad, 12)


def test_crop_and_labels(session):
    session.execute("crop", lambda d: pages.crop(d, [0], pymupdf.Rect(0, 0, 300, 400)))
    assert session.doc[0].rect == pymupdf.Rect(0, 0, 300, 400)
    session.execute("labels", lambda d: pages.set_labels(d, [{"startpage": 0, "style": "r", "prefix": "", "firstpagenum": 1}]))
    assert session.doc[1].get_label() == "ii"


def test_rotated_draw_maps_display_pixel(rotated_pdf):
    d = pymupdf.open(rotated_pdf)
    page = d[0]
    page.draw_rect(to_pdf(page, pymupdf.Rect(200, 100, 240, 140)), color=None, fill=(0, 0, 0))
    pix = page.get_pixmap(alpha=False)
    assert pix.pixel(220, 120) == (0, 0, 0)
    r = pymupdf.Rect(10, 20, 30, 50)
    back = to_pdf(page, to_display(page, r))
    assert back == r
