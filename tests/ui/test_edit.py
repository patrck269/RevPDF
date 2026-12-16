import pymupdf
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from revpdf.core.ops import images
from revpdf.ui.tools.edit_content import EditContentTool
from revpdf.ui.tools.link_tool import LinkTool
from tests.ui.conftest import settle


def _center(view, pno, rect):
    vr = view.pdf_rect_to_view(pno, rect)
    return QPoint(int(vr.center().x()), int(vr.center().y()))


def _open(win, qtbot, path, tool):
    tab = win.open_path(path)
    v = tab.view
    v.set_zoom(1.5)
    win.set_tool(tool)
    settle(qtbot, v)
    return tab, v


def test_edit_text_commit_and_undo(win, qtbot, sample_pdf):
    tool = EditContentTool(win)
    tab, v = _open(win, qtbot, sample_pdf, tool)
    v.goto(0)
    settle(qtbot, v)
    original = tab.session.doc[0].get_text()
    r = tab.session.doc[0].search_for("beta")[0]
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _center(v, 0, r))
    assert tool.edit is not None
    ed = tool.edit.widget
    assert ed.toPlainText() == "Page 0 alpha beta gamma"
    ed.moveCursor(ed.textCursor().MoveOperation.End)
    QTest.keyClicks(v, " DELTA")
    assert ed.toPlainText().endswith("gamma DELTA")
    QTest.keyClick(v, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: tool.edit is None, timeout=2000)
    text = tab.session.doc[0].get_text()
    assert "DELTA" in text and "alpha" in text
    assert tab.session.undo_label == "Edit Text"
    assert win.warnings == []
    tab.session.undo()
    assert tab.session.doc[0].get_text() == original


def test_escape_cancels_without_command(win, qtbot, sample_pdf):
    tool = EditContentTool(win)
    tab, v = _open(win, qtbot, sample_pdf, tool)
    r = tab.session.doc[0].search_for("alpha")[0]
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _center(v, 0, r))
    QTest.keyClicks(v, "zzz")
    QTest.keyClick(v, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: tool.edit is None, timeout=2000)
    assert not tab.session.can_undo


def test_drag_moves_image_and_delete(win, qtbot, sample_pdf):
    tool = EditContentTool(win)
    tab, v = _open(win, qtbot, sample_pdf, tool)
    v.goto(1)
    settle(qtbot, v)
    old = pymupdf.Rect(100, 300, 200, 400)
    a = _center(v, 1, old)
    b = a + QPoint(int(60 * v.zoom), int(30 * v.zoom))
    vp = v.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(vp, (a + b) / 2)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
    info = images.list_images(tab.session.doc[1])
    assert len(info) == 1
    assert abs(info[0].rect.x0 - 160) < 1.5 and abs(info[0].rect.y0 - 330) < 1.5
    assert tool.selected_image() is not None
    QTest.keyClick(v, Qt.Key.Key_Delete)
    assert images.list_images(tab.session.doc[1]) == []


def test_link_tool_drag_creates_link(win, qtbot, sample_pdf):
    tool = LinkTool(win)
    tool.ask = lambda view, target: {"kind": pymupdf.LINK_GOTO, "page": 2, "to": pymupdf.Point(0, 0)}
    tab, v = _open(win, qtbot, sample_pdf, tool)
    v.goto(0)
    settle(qtbot, v)
    a = v.pdf_rect_to_view(0, pymupdf.Rect(300, 300, 300, 300)).topLeft().toPoint()
    b = v.pdf_rect_to_view(0, pymupdf.Rect(400, 340, 400, 340)).topLeft().toPoint()
    vp = v.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
    links = tab.session.doc[0].get_links()
    assert len(links) == 1 and links[0]["page"] == 2
    assert abs(pymupdf.Rect(links[0]["from"]) - pymupdf.Rect(300, 300, 400, 340)) < 2


def test_bookmark_new_rename_style(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    panel = win.bookmarks_panel
    assert panel.new_bookmark("Intro")
    toc = tab.session.doc.get_toc(simple=False)
    assert [(e[0], e[1]) for e in toc] == [(1, "Intro")]
    item = panel.tree.topLevelItem(0)
    panel.tree.setCurrentItem(item)
    item.setText(0, "Overview")  # same path as an in-place rename
    assert panel.toggle_style("bold")
    toc = tab.session.doc.get_toc(simple=False)
    assert toc[0][1] == "Overview" and toc[0][3].get("bold")
    panel.tree.setCurrentItem(panel.tree.topLevelItem(0))
    assert panel.delete()
    assert tab.session.doc.get_toc() == []


def test_attachments_panel_add_save_delete(win, qtbot, sample_pdf, tmp_path):
    tab = win.open_path(sample_pdf)
    panel = win.attachments_panel
    src = tmp_path / "notes.txt"
    src.write_bytes(b"attached data")
    assert panel.add(str(src))
    assert panel.tree.topLevelItemCount() == 1
    item = panel.tree.topLevelItem(0)
    assert item.text(0) == "notes.txt" and item.text(1) == "13 bytes"
    panel.tree.setCurrentItem(item)
    out = tmp_path / "out.txt"
    assert panel.save_selected(str(out))
    assert out.read_bytes() == b"attached data"
    assert panel.delete_selected()
    assert panel.tree.topLevelItemCount() == 0
    assert tab.session.doc.embfile_count() == 0
