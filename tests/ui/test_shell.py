import pymupdf
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtGui import QPdfWriter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from revpdf.core.session import ChangeSet
from revpdf.ui.dialogs.print import PrintOptions, paint_document
from revpdf.ui.tools.select_text import SelectTextTool
from tests.ui.conftest import settle


def test_open_pages_and_thumbnails(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    assert tab is not None
    assert len(tab.view.items_) == 3
    assert win.thumbnails_panel.model.rowCount() == 3
    assert win.windowTitle() == "sample.pdf - RevPDF"


def test_zoom_changes_tile_scale(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    v = tab.view
    v.fit_width()
    settle(qtbot, v)
    s1 = v.items_[v.current_page].last_scale
    v.set_zoom(2)
    settle(qtbot, v)
    s2 = v.items_[v.current_page].last_scale
    assert abs(s2 - 2 * v.devicePixelRatioF()) < 1e-6
    assert s1 != s2


def test_find_beta(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    fb = tab.find_bar
    fb.open_bar("beta")
    fb.start_search()
    fb.finish()
    assert len(fb.hits) == 3
    assert fb.status.text() == "1 of 3"
    seen = [fb.view.current_hit]
    fb.next()
    seen.append(fb.view.current_hit)
    fb.next()
    seen.append(fb.view.current_hit)
    fb.next()
    assert fb.view.current_hit == seen[0]
    assert len(set(seen)) == 3
    fb.case.setChecked(True)
    fb.edit.setText("BETA")
    fb.start_search()
    fb.finish()
    assert fb.hits == []
    fb.case.setChecked(False)
    fb.whole.setChecked(True)
    fb.edit.setText("bet")
    fb.start_search()
    fb.finish()
    assert fb.hits == []


def _drag(view, a: QPoint, b: QPoint):
    vp = view.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(vp, (a + b) / 2)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)


def test_select_text_copies_alpha(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    v = tab.view
    v.set_zoom(1.5)
    v.goto(0)
    win.set_tool(SelectTextTool(win))
    r = v.doc[0].search_for("alpha")[0]
    vr = v.pdf_rect_to_view(0, r)
    a = QPoint(int(vr.left()) + 1, int(vr.center().y()))
    b = QPoint(int(vr.right()) - 1, int(vr.center().y()))
    _drag(v, a, b)
    assert win.current_tool().copy()
    assert QGuiApplication.clipboard().text() == "alpha"


def test_undo_redo_actions(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    undo = next(a for a in win.menu("Edit").actions() if a.text().startswith("&Undo"))
    redo = next(a for a in win.menu("Edit").actions() if a.text().startswith("&Redo"))
    assert not undo.isEnabled() and not redo.isEnabled()
    win.run_command("Add Text", lambda d: (d[0].insert_text((72, 200), "X"), ChangeSet(pages=frozenset({0})))[1])
    assert undo.isEnabled() and undo.text() == "&Undo Add Text"
    assert win.windowTitle() == "sample.pdf* - RevPDF"
    undo.trigger()
    assert not tab.session.can_undo and redo.isEnabled() and not undo.isEnabled()
    redo.trigger()
    assert tab.session.can_undo


def test_rotated_selection_lands_on_glyphs(win, qtbot, rotated_pdf):
    tab = win.open_path(rotated_pdf)
    v = tab.view
    v.set_zoom(1.0)
    v.goto(0)
    tool = SelectTextTool(win)
    win.set_tool(tool)
    r = v.doc[0].search_for("gamma")[0]
    tool.sel.double(v, 0, r.tl + (r.br - r.tl) * 0.5)
    assert tool.sel.text(v) == "gamma"
    from revpdf.ui.viewer.view import qrect

    v.centerOn(qrect(v.pdf_to_scene(0, r)).center())  # docks may leave the word outside a narrow viewport
    settle(qtbot, v)
    img = v.viewport().grab().toImage()
    q = tool.sel.quads(v)[0]
    vr = v.pdf_rect_to_view(0, q.rect)
    assert vr.height() > vr.width()  # rotated 90°: the word runs vertically on screen
    dark = 0
    for y in range(int(vr.top()), int(vr.bottom())):
        for x in range(int(vr.left()), int(vr.right())):
            if img.pixelColor(x, y).lightness() < 90:
                dark += 1
    assert dark > 20
    # selection tint present (blue channel dominates on background pixels inside the rect)
    blueish = sum(1 for y in range(int(vr.top()), int(vr.bottom())) for x in range(int(vr.left()), int(vr.right()))
                  if (c := img.pixelColor(x, y)).blue() > c.red() + 30)
    assert blueish > 20


def test_print_to_pdf(win, qtbot, sample_pdf, tmp_path):
    tab = win.open_path(sample_pdf)
    # QPrinter construction blocks for seconds on machines whose default printer is
    # unreachable, so the shared paint path is exercised through QPdfWriter.
    out = tmp_path / "printed.pdf"
    writer = QPdfWriter(str(out))
    writer.setResolution(150)
    paint_document(writer, tab.session.doc, PrintOptions(list(range(3))))
    del writer
    d = pymupdf.open(out)
    assert d.page_count == 3
    assert d[0].get_images()


def test_dirty_close_prompts(win, qtbot, sample_pdf, monkeypatch):
    tab = win.open_path(sample_pdf)
    win.run_command("t", lambda d: (d[0].insert_text((72, 200), "X"), ChangeSet())[1])
    asked = []
    monkeypatch.setattr(win, "ask_save", lambda t: asked.append(t) or QMessageBox.StandardButton.Cancel)
    assert not win.close_tab(tab)
    assert asked == [tab] and win.tabs.count() == 1
    monkeypatch.setattr(win, "ask_save", lambda t: QMessageBox.StandardButton.Discard)
    assert win.close_tab(tab)
    assert win.tabs.count() == 0
    assert win.central.currentWidget() is win.home
