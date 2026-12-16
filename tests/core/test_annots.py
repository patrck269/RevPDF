import json

import pymupdf
import pytest

from revpdf.core import geometry
from revpdf.core.ops import annots as A
from revpdf.core.session import CommandError, DocumentSession

AUTHOR = "Tester"


def _open(path):
    return DocumentSession.open(path, lambda: None)


def _reopened(s):
    return pymupdf.open(s.work)


def _png(w=60, h=20):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False)
    pix.clear_with(40)
    return pix.tobytes("png")


def _ink_bbox(page, clip=None):
    """Display-space bbox of non-white pixels."""
    pix = page.get_pixmap(alpha=False, clip=clip)
    x0, y0 = (clip.x0, clip.y0) if clip else (0, 0)
    xs, ys = [], []
    s, n, w = pix.samples, pix.n, pix.width
    for y in range(pix.height):
        for x in range(w):
            i = (y * w + x) * n
            if s[i] < 200 or s[i + 1] < 200 or s[i + 2] < 200:
                xs.append(x)
                ys.append(y)
    return pymupdf.Rect(min(xs) + x0, min(ys) + y0, max(xs) + x0 + 1, max(ys) + y0 + 1)


def _cases(tmp_path):
    att = tmp_path / "notes.txt"
    att.write_text("attached")
    st = A.Style()
    return [
        ("Highlight", lambda d: A.add_markup(d, 0, "highlight", d[0].search_for("alpha", quads=True), st, AUTHOR)),
        ("Underline", lambda d: A.add_markup(d, 0, "underline", d[0].search_for("beta", quads=True), st, AUTHOR)),
        ("StrikeOut", lambda d: A.add_markup(d, 0, "strikeout", d[0].search_for("gamma", quads=True), st, AUTHOR)),
        ("Squiggly", lambda d: A.add_markup(d, 0, "squiggly", d[0].search_for("Page", quads=True), st, AUTHOR)),
        ("Text", lambda d: A.add_note(d, 0, (300, 300), "a note", A.Style(stroke=(1, 0.8, 0)), AUTHOR)),
        ("FreeText", lambda d: A.add_freetext(d, 0, (100, 400, 300, 450), "text box", st, AUTHOR)),
        ("FreeText", lambda d: A.add_freetext(d, 0, (100, 500, 300, 530), "typed", A.Style(width=0), AUTHOR,
                                              border=False)),
        ("FreeText", lambda d: A.add_freetext(d, 0, (300, 600, 450, 650), "callout", st, AUTHOR,
                                              callout=[(200, 700), (300, 625)])),
        ("Line", lambda d: A.add_shape(d, 0, "line", [(100, 100), (200, 150)], st, AUTHOR)),
        ("Line", lambda d: A.add_shape(d, 0, "arrow", [(100, 200), (200, 250)], st, AUTHOR)),
        ("Square", lambda d: A.add_shape(d, 0, "rect", [(300, 100), (400, 160)], st, AUTHOR)),
        ("Circle", lambda d: A.add_shape(d, 0, "ellipse", [(300, 200), (400, 260)], st, AUTHOR)),
        ("Polygon", lambda d: A.add_shape(d, 0, "polygon", [(50, 300), (90, 300), (70, 340)], st, AUTHOR)),
        ("PolyLine", lambda d: A.add_shape(d, 0, "polyline", [(50, 400), (90, 420), (70, 440)], st, AUTHOR)),
        ("Polygon", lambda d: A.add_shape(d, 0, "cloud", [(450, 300), (550, 300), (500, 380)], st, AUTHOR)),
        ("Ink", lambda d: A.add_ink(d, 0, [[(100, 700), (120, 720), (140, 700)], [(150, 700), (160, 720)]], st,
                                    AUTHOR)),
        ("Stamp", lambda d: A.add_stamp(d, 0, (400, 400, 550, 450), pymupdf.STAMP_Approved, AUTHOR)),
        ("Stamp", lambda d: A.add_stamp(d, 0, (400, 500, 550, 550), _png(), AUTHOR)),
        ("Caret", lambda d: A.add_caret(d, 0, (250, 72), st, AUTHOR)),
        ("FileAttachment", lambda d: A.add_file_attachment(d, 0, (500, 72), str(att), AUTHOR)),
    ]


@pytest.mark.parametrize("index", range(20))
def test_add_creates_type_and_survives_reopen(sample_pdf, tmp_path, index):
    expected, fn = _cases(tmp_path)[index]
    s = _open(sample_pdf)
    try:
        s.execute("add", fn)
        infos = A.list_annots(s.doc, 0)
        assert [i.type for i in infos] == [expected]
        assert infos[0].author == AUTHOR
        assert infos[0].mod_date.startswith("D:") or expected == "FileAttachment"
        d = _reopened(s)
        assert [a.type[1] for a in d[0].annots()] == [expected]
        d.close()
    finally:
        s.close()


def test_special_properties(sample_pdf, tmp_path):
    s = _open(sample_pdf)
    try:
        for _, fn in _cases(tmp_path):
            s.execute("add", fn)
        by = {}
        page = s.doc[0]
        for a in page.annots():
            by.setdefault(a.type[1], []).append(a)
        line, arrow = by["Line"]
        assert line.line_ends == (0, 0)
        assert arrow.line_ends[1] == pymupdf.PDF_ANNOT_LE_CLOSED_ARROW
        poly, cloud = by["Polygon"]
        assert poly.border["clouds"] <= 0 and cloud.border["clouds"] == 2
        assert sorted(A.intent(a) for a in by["FreeText"]) == ["", "", "FreeTextCallout"]
        assert by["Text"][0].info["content"] == "a note"
        assert by["FileAttachment"][0].file_info["filename"] == "notes.txt"
    finally:
        s.close()


def test_highlight_on_rotated_page_tints_word(rotated_pdf):
    s = _open(rotated_pdf)
    try:
        page = s.doc[0]
        quads = page.search_for("beta", quads=True)
        disp = geometry.to_display(page, quads[0].rect)
        s.execute("hl", lambda d: A.add_markup(d, 0, "highlight", quads, A.Style(stroke=(1, 1, 0)), AUTHOR))
        page = s.doc[0]
        c = (disp.tl + disp.br) / 2
        # one pixel row through the word's display center: glyph ink stays dark, the gaps turn yellow
        pix = page.get_pixmap(alpha=False, clip=pymupdf.Rect(disp.x0, c.y - 1, disp.x1, c.y + 1))
        yellow = 0
        for x in range(pix.width):
            r, g, b = pix.pixel(x, 0)
            if r > 200 and g > 200 and b < 120:
                yellow += 1
        assert yellow > pix.width * 0.3
    finally:
        s.close()


def test_update_move_delete(sample_pdf):
    s = _open(sample_pdf)
    try:
        s.execute("rect", lambda d: A.add_shape(d, 0, "rect", [(100, 100), (200, 150)], A.Style(), AUTHOR))
        info = A.list_annots(s.doc, 0)[0]
        xref, r0 = info.xref, info.rect
        assert abs(r0 - pymupdf.Rect(100, 100, 200, 150)) < 0.01

        blue = A.Style(stroke=(0, 0, 1), fill=(1, 1, 0), width=3, opacity=0.5, dashes=(3, 3))
        s.execute("upd", lambda d: A.update_annot(d, 0, xref, style=blue, contents="hello", author="Other"))
        st = A.read_style(s.doc, 0, xref)
        assert st.stroke == (0, 0, 1) and st.fill == (1, 1, 0) and st.width == 3
        assert abs(st.opacity - 0.5) < 1e-3 and st.dashes == (3, 3)
        info = A.get_annot(s.doc, 0, xref)
        assert (info.contents, info.author) == ("hello", "Other")
        s.execute("clear", lambda d: A.update_annot(d, 0, xref, contents=""))
        assert A.get_annot(s.doc, 0, xref).contents == ""

        r1 = A.get_annot(s.doc, 0, xref).rect
        s.execute("move", lambda d: A.move_annot(d, 0, xref, 10, 20))
        r2 = A.get_annot(s.doc, 0, xref).rect
        assert abs(r2.x0 - r1.x0 - 10) < 0.01 and abs(r2.y0 - r1.y0 - 20) < 0.01

        s.execute("resize", lambda d: A.update_annot(d, 0, xref, rect=(300, 300, 400, 380)))
        r3 = A.get_annot(s.doc, 0, xref).rect
        assert abs(r3.x0 - 300) < 2 and abs(r3.y1 - 380) < 2
        assert r0 != r3

        s.execute("del", lambda d: A.delete_annot(d, 0, xref))
        assert A.list_annots(s.doc, 0) == []
        s.undo()
        assert [i.xref for i in A.list_annots(s.doc, 0)] == [xref]
        with pytest.raises(CommandError):
            s.execute("bad", lambda d: A.delete_annot(d, 0, 99999))
    finally:
        s.close()


def test_move_vertex_types_keeps_xref(sample_pdf):
    s = _open(sample_pdf)
    try:
        st = A.Style()
        s.execute("l", lambda d: A.add_shape(d, 0, "line", [(100, 100), (200, 150)], st, AUTHOR))
        s.execute("h", lambda d: A.add_markup(d, 0, "highlight", d[0].search_for("alpha", quads=True), st, AUTHOR))
        s.execute("i", lambda d: A.add_ink(d, 0, [[(100, 700), (120, 720)]], st, AUTHOR))
        s.execute("c", lambda d: A.add_freetext(d, 0, (300, 600, 450, 650), "c", st, AUTHOR,
                                                callout=[(200, 700), (300, 625)]))
        before = {a.xref: (a.type[1], a.vertices) for a in s.doc[0].annots()}
        for xref in before:
            s.execute("mv", lambda d, x=xref: A.move_annot(d, 0, x, 5, -5))
        after = {a.xref: a.vertices for a in s.doc[0].annots()}
        assert set(after) == set(before)

        def flat(v):
            out = []
            for p in v:
                if p and isinstance(p[0], (tuple, list)):
                    out.extend(p)
                else:
                    out.append(p)
            return out

        for xref, (_t, v) in before.items():
            for p, q in zip(flat(v), flat(after[xref])):
                assert abs(q[0] - p[0] - 5) < 0.01 and abs(q[1] - p[1] + 5) < 0.01
    finally:
        s.close()


def test_flatten_keeps_pixels(sample_pdf):
    s = _open(sample_pdf)
    try:
        st = A.Style()
        s.execute("a", lambda d: A.add_shape(d, 0, "rect", [(300, 100), (400, 160)], A.Style(fill=(0, 0, 1)), AUTHOR))
        s.execute("b", lambda d: A.add_markup(d, 0, "highlight", d[0].search_for("alpha", quads=True),
                                              A.Style(stroke=(1, 1, 0)), AUTHOR))
        s.execute("c", lambda d: A.add_freetext(d, 0, (100, 400, 300, 450), "flat text", st, AUTHOR))
        s.execute("d", lambda d: A.add_ink(d, 1, [[(100, 700), (200, 720)]], st, AUTHOR))
        before = [s.doc[p].get_pixmap(dpi=36, alpha=False).samples for p in range(2)]
        s.execute("flatten", A.flatten)
        for p in range(3):
            assert A.list_annots(s.doc, p) == []
            assert not list(s.doc[p].annots())
        after = [s.doc[p].get_pixmap(dpi=36, alpha=False).samples for p in range(2)]
        for b, a in zip(before, after):
            assert len(a) == len(b)
            diff = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
            assert diff < 2.0
    finally:
        s.close()


def test_stamp_upright_on_rotated_page(rotated_pdf):
    s = _open(rotated_pdf)
    try:
        page = s.doc[0]
        disp = pymupdf.Rect(300, 300, 450, 350)
        rect = geometry.to_pdf(page, disp)
        s.execute("stamp", lambda d: A.add_stamp(d, 0, rect, pymupdf.STAMP_Approved, AUTHOR))
        bbox = _ink_bbox(s.doc[0], disp + (-10, -10, 10, 10))
        assert bbox.width > bbox.height * 2
    finally:
        s.close()


def test_style_dict_roundtrip():
    st = A.Style(stroke=(0, 1, 0), fill=None, dashes=(2, 1), line_ends=(0, 5))
    back = A.Style.from_dict(json.loads(json.dumps(st.to_dict())))
    assert back == st
    assert A.Style.from_dict({"stroke": [1, 0, 0]}).stroke == (1, 0, 0)
