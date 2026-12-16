import pymupdf
import pytest

from revpdf.core.ops import links, toc
from revpdf.core.session import DocumentSession


@pytest.mark.parametrize("fixture", ["sample_pdf", "rotated_pdf"])
def test_link_add_read_update_delete(fixture, request):
    s = DocumentSession.open(request.getfixturevalue(fixture), lambda: None)
    try:
        r = pymupdf.Rect(72, 100, 200, 130)
        s.execute("Link", lambda d: links.add_link(d, 0, r, {"kind": pymupdf.LINK_URI, "uri": "https://example.com"}))
        got = links.list_links(s.doc[0])
        assert len(got) == 1 and got[0]["uri"] == "https://example.com"
        assert abs(got[0]["rect"] - r) < 0.5
        xref = got[0]["xref"]
        r2 = pymupdf.Rect(80, 200, 160, 220)
        s.execute("Edit Link", lambda d: links.update_link(d, 0, xref, r2, {"kind": pymupdf.LINK_GOTO, "page": 2,
                                                                            "to": pymupdf.Point(0, 50)}))
        got = links.list_links(s.doc[0])
        assert len(got) == 1 and got[0]["kind"] == pymupdf.LINK_GOTO and got[0]["page"] == 2
        assert abs(got[0]["rect"] - r2) < 0.5
        s.execute("Delete Link", lambda d: links.delete_link(d, 0, got[0]["xref"]))
        assert links.list_links(s.doc[0]) == []
    finally:
        s.close()


def test_set_toc_persists_color(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        entries = [[1, "First", 1, {"kind": pymupdf.LINK_GOTO, "to": pymupdf.Point(0, 72), "color": (1, 0, 0), "bold": True}],
                   [2, "Child", 2, {"kind": pymupdf.LINK_GOTO, "to": pymupdf.Point(0, 72)}]]
        s.execute("Bookmarks", lambda d: toc.set_toc(d, entries))
        got = pymupdf.open(s.work).get_toc(simple=False)
        assert [(e[0], e[1], e[2]) for e in got] == [(1, "First", 1), (2, "Child", 2)]
        assert tuple(round(c, 3) for c in got[0][3]["color"]) == (1, 0, 0) and got[0][3]["bold"]
    finally:
        s.close()
