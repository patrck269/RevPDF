import pymupdf
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from revpdf.core import geometry
from revpdf.core.ops import annots
from revpdf.ui.tools.annot_tools import make_tool
from revpdf.ui.tools.hand import HandTool
from revpdf.ui.tools.select_object import SelectObjectTool
from tests.ui.conftest import settle

NONE = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton


def _drag(view, a: QPoint, b: QPoint, mods=NONE):
    vp = view.viewport()
    QTest.mousePress(vp, LEFT, mods, a)
    QTest.mouseMove(vp, (a + b) / 2)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, LEFT, mods, b)


def _click(view, p: QPoint):
    QTest.mouseClick(view.viewport(), LEFT, NONE, p)


def _view_pt(view, pno, pt) -> QPoint:
    p = view.pdf_to_scene(pno, pymupdf.Point(pt))
    return view.mapFromScene(QPointF(p.x, p.y))


def _view_rect(view, pno, r: pymupdf.Rect) -> tuple[QPoint, QPoint]:
    return _view_pt(view, pno, r.tl), _view_pt(view, pno, r.br)


def _setup(win, qtbot, path, zoom=1.0, pno=0):
    tab = win.open_path(path)
    v = tab.view
    qtbot.wait(10)  # default zoom is applied on a 0-ms timer
    v.set_zoom(zoom)
    v.goto(pno)
    settle(qtbot, v)
    return tab, v


@pytest.mark.parametrize("zoom", [1.0, 2.0])
def test_rect_drag_creates_square(win, qtbot, sample_pdf, zoom):
    tab, v = _setup(win, qtbot, sample_pdf, zoom)
    win.set_tool(make_tool(win, "rect"))
    target = pymupdf.Rect(100, 150, 250, 260)
    _drag(v, *_view_rect(v, 0, target))
    infos = annots.list_annots(tab.session.doc, 0)
    assert [i.type for i in infos] == ["Square"]
    got = geometry.to_display(tab.session.doc[0], infos[0].rect)
    for g, t in zip(got, target):
        assert abs(g - t) <= 1.0


def test_rect_drag_on_rotated_page(win, qtbot, rotated_pdf):
    tab, v = _setup(win, qtbot, rotated_pdf, 1.0)
    win.set_tool(make_tool(win, "rect"))
    page = tab.session.doc[0]
    disp_target = pymupdf.Rect(100, 150, 250, 220)
    a = _view_pt(v, 0, geometry.to_pdf(page, disp_target.tl))
    b = _view_pt(v, 0, geometry.to_pdf(page, disp_target.br))
    _drag(v, a, b)
    info = annots.list_annots(tab.session.doc, 0)[0]
    got = geometry.to_display(tab.session.doc[0], info.rect)
    for g, t in zip(got, disp_target):
        assert abs(g - t) <= 1.0


def test_select_delete_undo(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    win.set_tool(make_tool(win, "rect"))
    _drag(v, *_view_rect(v, 0, pymupdf.Rect(100, 150, 250, 260)))
    xref = annots.list_annots(tab.session.doc, 0)[0].xref

    tool = SelectObjectTool(win)
    win.set_tool(tool)
    _click(v, _view_pt(v, 0, pymupdf.Point(175, 200)))
    assert tool.selection == (0, xref)
    QTest.keyClick(v, Qt.Key.Key_Delete)
    assert annots.list_annots(tab.session.doc, 0) == []
    tab.session.undo()
    assert [i.xref for i in annots.list_annots(tab.session.doc, 0)] == [xref]


def test_hand_click_selects_and_drag_moves(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    s = tab.session
    s.execute("rect", lambda d: annots.add_shape(d, 0, "rect", [(100, 150), (250, 260)], annots.Style(), "me"))
    info = annots.list_annots(s.doc, 0)[0]
    win.set_tool(HandTool(win))
    a = _view_pt(v, 0, pymupdf.Point(175, 200))
    b = _view_pt(v, 0, pymupdf.Point(205, 240))
    revs = s.revision
    _drag(v, a, b)
    tool = win.current_tool()
    assert isinstance(tool, SelectObjectTool)
    assert tool.selection == (0, info.xref)
    moved = annots.get_annot(s.doc, 0, info.xref).rect
    assert abs(moved.x0 - info.rect.x0 - 30) < 1 and abs(moved.y0 - info.rect.y0 - 40) < 1
    assert s.revision == revs + 1  # one command per drag
    # clicking empty space returns to the Hand tool
    _click(v, _view_pt(v, 0, pymupdf.Point(500, 600)))
    assert isinstance(win.current_tool(), HandTool)


def test_resize_handle(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    s = tab.session
    s.execute("rect", lambda d: annots.add_shape(d, 0, "rect", [(100, 150), (250, 260)], annots.Style(), "me"))
    xref = annots.list_annots(s.doc, 0)[0].xref
    tool = SelectObjectTool(win)
    win.set_tool(tool)
    tool.select(0, xref)
    _drag(v, _view_pt(v, 0, pymupdf.Point(250, 260)), _view_pt(v, 0, pymupdf.Point(300, 320)))
    r = annots.get_annot(s.doc, 0, xref).rect
    assert abs(r.x1 - 300) < 1 and abs(r.y1 - 320) < 1 and abs(r.x0 - 100) < 1


def test_highlight_drag_over_text(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf, 1.5)
    win.set_tool(make_tool(win, "highlight"))
    r = tab.session.doc[0].search_for("alpha")[0]
    vr = v.pdf_rect_to_view(0, r)
    y = int(vr.center().y())
    _drag(v, QPoint(int(vr.left()) + 1, y), QPoint(int(vr.right()) - 1, y))
    infos = annots.list_annots(tab.session.doc, 0)
    assert [i.type for i in infos] == ["Highlight"]
    page = tab.session.doc[0]
    xs = [p[0] for p in page.load_annot(infos[0].xref).vertices]
    assert abs(min(xs) - r.x0) < 1.5 and abs(max(xs) - r.x1) < 1.5


def test_note_editor_commits(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    tool = make_tool(win, "note")
    win.set_tool(tool)
    _click(v, _view_pt(v, 0, pymupdf.Point(300, 300)))
    ed = tool.editor
    assert ed is not None
    ed.insertPlainText("Check this")
    QTest.keyClick(ed, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: annots.list_annots(tab.session.doc, 0) != [], timeout=2000)
    info = annots.list_annots(tab.session.doc, 0)[0]
    assert (info.type, info.contents) == ("Text", "Check this")


def test_note_escape_cancels(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    tool = make_tool(win, "note")
    win.set_tool(tool)
    _click(v, _view_pt(v, 0, pymupdf.Point(300, 300)))
    tool.editor.insertPlainText("nope")
    QTest.keyClick(tool.editor, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: tool.editor is None, timeout=2000)
    assert annots.list_annots(tab.session.doc, 0) == []


def test_textbox_click_away_commits(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    tool = make_tool(win, "textbox")
    win.set_tool(tool)
    _drag(v, *_view_rect(v, 0, pymupdf.Rect(100, 400, 300, 450)))
    tool.editor.insertPlainText("Boxed text")
    _click(v, _view_pt(v, 0, pymupdf.Point(400, 650)))  # click away
    infos = annots.list_annots(tab.session.doc, 0)
    assert [(i.type, i.contents) for i in infos] == [("FreeText", "Boxed text")]
    assert abs(infos[0].box.x0 - 100) < 1 and abs(infos[0].box.y1 - 450) < 1


def test_polygon_clicks_enter(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    win.set_tool(make_tool(win, "cloud"))
    for p in [(100, 300), (200, 300), (150, 380)]:
        _click(v, _view_pt(v, 0, pymupdf.Point(p)))
    QTest.keyClick(v, Qt.Key.Key_Return)
    infos = annots.list_annots(tab.session.doc, 0)
    assert [i.type for i in infos] == ["Polygon"] and infos[0].cloud


def test_ink_strokes_join(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    tool = make_tool(win, "ink")
    win.set_tool(tool)
    _drag(v, _view_pt(v, 0, pymupdf.Point(100, 500)), _view_pt(v, 0, pymupdf.Point(200, 520)))
    _drag(v, _view_pt(v, 0, pymupdf.Point(100, 540)), _view_pt(v, 0, pymupdf.Point(200, 560)))
    assert annots.list_annots(tab.session.doc, 0) == []  # waiting for more strokes
    tool.commit()
    page = tab.session.doc[0]
    inks = [a for a in page.annots() if a.type[1] == "Ink"]
    assert len(inks) == 1 and len(inks[0].vertices) == 2


def test_comments_panel_lists_filters_and_selects(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    s = tab.session
    st = annots.Style()
    s.execute("n", lambda d: annots.add_note(d, 0, (300, 300), "first note", st, "Ann"))
    s.execute("n", lambda d: annots.add_note(d, 2, (300, 300), "second note", st, "Bob"))
    s.execute("r", lambda d: annots.add_shape(d, 2, "rect", [(100, 100), (200, 200)], st, "Bob"))
    panel = win.comments_panel
    panel.drain()
    keys = panel.comment_keys()
    assert len(keys) == 3 and {k[0] for k in keys} == {0, 2}
    panel.filter.setText("second")
    assert len(panel.comment_keys()) == 1
    panel.filter.setText("")
    panel.types.setCurrentIndex(panel.types.findData("Square"))
    assert len(panel.comment_keys()) == 1
    panel.types.setCurrentIndex(0)

    item = panel.tree.topLevelItem(1).child(0)
    panel._clicked(item)
    tool = win.current_tool()
    assert isinstance(tool, SelectObjectTool) and tool.selection == item.data(0, Qt.ItemDataRole.UserRole)

    panel.set_contents(0, keys[0][1], "edited")
    panel.drain()
    assert annots.get_annot(s.doc, 0, keys[0][1]).contents == "edited"
    panel.tree.setCurrentItem(panel.tree.topLevelItem(0).child(0))
    panel.delete_selected()
    panel.drain()
    assert len(panel.comment_keys()) == 2


def test_selection_action_highlights(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    quads = tab.session.doc[0].search_for("beta", quads=True)
    acts = [f(0, quads, "beta") for f in win.selection_actions]
    act = next(a for a in acts if a is not None and a.text() == "Underline")
    act.trigger()
    assert [i.type for i in annots.list_annots(tab.session.doc, 0)] == ["Underline"]


def test_tool_actions_follow_annotate_permission(win, qtbot, encrypted_pdf, monkeypatch):
    monkeypatch.setattr(win, "password_prompt", lambda title: (lambda: "u"))
    tab = win.open_path(encrypted_pdf)
    assert tab is not None
    acts = [a for a in win.tool_group.actions() if a.data() == "annot_highlight"]
    assert acts and not acts[0].isEnabled()


def test_callout_typewriter_and_stamp_tools(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    s = tab.session
    tool = make_tool(win, "callout")
    win.set_tool(tool)
    _click(v, _view_pt(v, 0, pymupdf.Point(80, 500)))              # tip
    _drag(v, *_view_rect(v, 0, pymupdf.Rect(200, 400, 360, 440)))   # box
    tool.editor.insertPlainText("See here")
    tool.finish_pending()
    tool = make_tool(win, "typewriter")
    win.set_tool(tool)
    _click(v, _view_pt(v, 0, pymupdf.Point(100, 600)))
    tool.editor.insertPlainText("typed words")
    win.set_tool(make_tool(win, "stamp", stamp=pymupdf.STAMP_Draft))  # tool change commits
    _click(v, _view_pt(v, 0, pymupdf.Point(400, 700)))
    page = s.doc[0]
    got = sorted((a.type[1], annots.intent(a), a.info["content"]) for a in page.annots())
    assert got == [("FreeText", "", "typed words"), ("FreeText", "FreeTextCallout", "See here"),
                   ("Stamp", "", "Draft")]
    call = next(a for a in page.annots() if annots.intent(a) == "FreeTextCallout")
    assert abs(pymupdf.Point(call.vertices[0]) - pymupdf.Point(80, 500)) < 1.5


def test_double_click_edits_freetext(win, qtbot, sample_pdf):
    tab, v = _setup(win, qtbot, sample_pdf)
    s = tab.session
    s.execute("t", lambda d: annots.add_freetext(d, 0, (100, 400, 300, 450), "old text", annots.Style(), "me"))
    xref = annots.list_annots(s.doc, 0)[0].xref
    tool = SelectObjectTool(win)
    win.set_tool(tool)
    tool.select(0, xref)
    tool.edit_contents()
    tool.editor.setPlainText("new text")
    _click(v, _view_pt(v, 0, pymupdf.Point(400, 700)))  # click away commits
    assert annots.get_annot(s.doc, 0, xref).contents == "new text"


@pytest.mark.parametrize("kind", ["highlight", "note", "textbox", "typewriter", "callout", "line", "arrow", "rect",
                                  "polygon", "ink", "stamp", "attach"])
def test_properties_dialog_roundtrip(win, kind):
    from revpdf.ui.dialogs.annot_properties import AnnotPropertiesDialog
    from revpdf.ui.tools.annot_tools import tool_style

    st = tool_style(kind)
    dlg = AnnotPropertiesDialog(win, st, kind, author="A", contents="C")
    new, author, contents, make_default = dlg.values()
    assert (author, contents, make_default) == ("A", "C", False)
    assert new.opacity == st.opacity and new.fontsize == st.fontsize and new.line_ends == tuple(st.line_ends)
    dlg.deleteLater()


def test_comments_dock_follows_comment_mode(win, qtbot, sample_pdf):
    win.open_path(sample_pdf)
    dock = win.comments_panel.parentWidget()
    assert not dock.isVisible()
    win.set_mode("Comment")
    assert dock.isVisible()
    win.set_mode("Home")
    assert not dock.isVisible()
