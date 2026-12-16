import io

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget

from revpdf.core.ops import fillsign, forms
from revpdf.ui.dialogs.field_properties import FieldPropertiesDialog
from revpdf.ui.tools import form_tools
from revpdf.ui.tools.form_tools import AddFieldTool, FieldSelectTool
from revpdf.ui.tools.sign_tool import FillTextTool, MarkTool, SignTool
from tests.ui.conftest import settle

LEFT = Qt.MouseButton.LeftButton
NOMOD = Qt.KeyboardModifier.NoModifier


def _open(win, qtbot, path):
    tab = win.open_path(path)
    v = tab.view
    qtbot.wait(10)  # let the deferred default zoom run first
    v.set_zoom(1.0)
    v.goto(0)
    settle(qtbot, v)
    return tab, v


def _field(doc, name):
    return next(f for f in forms.list_fields(doc) if f.name == name)


def _center(v, pno, rect) -> QPoint:
    return v.pdf_rect_to_view(pno, rect).center().toPoint()


def _drag(v, a: QPoint, b: QPoint):
    vp = v.viewport()
    QTest.mousePress(vp, LEFT, NOMOD, a)
    QTest.mouseMove(vp, (a + b) / 2)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, LEFT, NOMOD, b)


def _values(doc):
    return {f.name: f.value for f in forms.list_fields(doc)}


def test_click_type_enter_sets_value(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    f = _field(v.doc, "a")
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, _center(v, 0, f.rect))
    ed = win.form_filler.editor
    assert ed is not None and isinstance(ed.widget, QLineEdit)
    ed.widget.selectAll()
    QTest.keyClicks(ed.widget, "40")
    QTest.keyClick(ed.widget, Qt.Key.Key_Return)
    assert win.form_filler.editor is None
    vals = _values(tab.session.doc)
    assert vals["a"] == "40" and vals["total"] == "42"
    assert tab.session.undo_label == "Fill Form Field"


def test_tab_moves_to_next_field_and_escape_cancels(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, _center(v, 0, _field(v.doc, "a").rect))
    ed = win.form_filler.editor
    ed.widget.selectAll()
    QTest.keyClicks(ed.widget, "5")
    QTest.keyClick(ed.widget, Qt.Key.Key_Tab)
    nxt = win.form_filler.editor
    assert nxt is not None and nxt.field.name == "b"
    QTest.keyClicks(nxt.widget, "99")
    QTest.keyClick(nxt.widget, Qt.Key.Key_Escape)
    assert win.form_filler.editor is None
    vals = _values(tab.session.doc)
    assert vals["a"] == "5" and vals["b"] == "2"


def test_checkbox_click_toggles(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    pt = _center(v, 0, _field(v.doc, "agree").rect)
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, pt)
    assert _values(tab.session.doc)["agree"] == "Yes"
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, pt)
    assert _values(tab.session.doc)["agree"] in ("Off", "")


def test_rejected_value_reported_in_status_bar(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    spec = forms.FieldSpec("text", "v", pymupdf.Rect(300, 72, 450, 96), scripts={"validate": "event.rc = false;"})
    assert win.run_command("Add", lambda d: forms.add_field(d, 0, spec))
    revision = tab.session.revision
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, _center(v, 0, _field(v.doc, "v").rect))
    ed = win.form_filler.editor
    QTest.keyClicks(ed.widget, "nope")
    QTest.keyClick(ed.widget, Qt.Key.Key_Return)
    assert "rejected" in win.msg.text()
    assert tab.session.revision == revision
    assert win.warnings == []


def test_combo_and_list_popups_commit_choice(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    for kind, name, y in (("combo", "c", 300), ("list", "l", 340)):
        spec = forms.FieldSpec(kind, name, pymupdf.Rect(300, y, 450, y + 30), options=["one", "two", "three"])
        assert win.run_command("Add", lambda d, spec=spec: forms.add_field(d, 0, spec))
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, _center(v, 0, _field(v.doc, "c").rect))
    combo = win.form_filler.editor.widget
    assert isinstance(combo, QComboBox) and combo.count() == 3
    combo.setCurrentIndex(1)
    combo.activated.emit(1)
    assert win.form_filler.editor is None and _values(tab.session.doc)["c"] == "two"
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, _center(v, 0, _field(v.doc, "l").rect))
    lst = win.form_filler.editor.widget
    assert isinstance(lst, QListWidget)
    item = lst.item(2)
    QTest.mouseClick(lst.viewport(), LEFT, NOMOD, lst.visualItemRect(item).center())
    assert win.form_filler.editor is None and _values(tab.session.doc)["l"] == "three"


def test_read_only_field_ignores_clicks(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    f = _field(v.doc, "a")
    spec = forms.spec_of(v.doc, 0, f.xref)
    spec.flags |= forms.READ_ONLY
    assert win.run_command("RO", lambda d: forms.update_field(d, 0, f.xref, spec))
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, _center(v, 0, f.rect))
    assert win.form_filler.editor is None


def _png(w=200, h=100):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for x in range(w):
        img.putpixel((x, h // 2), (0, 0, 80, 255))
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def test_place_signature_at_drag_rect(win, qtbot, sample_pdf):
    tab, v = _open(win, qtbot, sample_pdf)
    path = fillsign.save_signature(_png())
    try:
        win.set_tool(SignTool(win, str(path)))
        target = pymupdf.Rect(100, 300, 300, 400)
        vr = v.pdf_rect_to_view(0, target)
        a = vr.topLeft().toPoint()
        b = vr.bottomRight().toPoint()
        before = len(v.doc[0].get_image_info())
        _drag(v, a, b)
        infos = tab.session.doc[0].get_image_info()
        assert len(infos) == before + 1
        bbox = pymupdf.Rect(infos[-1]["bbox"])
        placed = v.scene_to_pdf(0, pymupdf.Rect(v.mapToScene(a).x(), v.mapToScene(a).y(),
                                                v.mapToScene(b).x(), v.mapToScene(b).y()))
        for got, want in zip(bbox, placed):
            assert abs(got - want) < 1.5
    finally:
        fillsign.delete_signature(path)


def test_add_field_tool_drag_creates_field(win, qtbot, sample_pdf, monkeypatch):
    shown = []
    monkeypatch.setattr(form_tools, "show_field_properties", lambda *a: shown.append(a) or False)
    tab, v = _open(win, qtbot, sample_pdf)
    win.set_tool(AddFieldTool(win, "text"))
    target = pymupdf.Rect(100, 200, 300, 230)
    vr = v.pdf_rect_to_view(0, target)
    _drag(v, vr.topLeft().toPoint(), vr.bottomRight().toPoint())
    fs = forms.list_fields(tab.session.doc)
    assert [(f.name, f.kind) for f in fs] == [("Text1", "text")]
    for got, want in zip(fs[0].rect, target):
        assert abs(got - want) < 1.5
    assert shown and isinstance(win.current_tool(), FieldSelectTool)
    assert win.current_tool().selected == (0, fs[0].xref)
    assert win.fields_panel.tree.topLevelItem(0).childCount() == 1


def test_select_tool_move_delete_undo(win, qtbot, form_pdf):
    tab, v = _open(win, qtbot, form_pdf)
    tool = FieldSelectTool(win)
    win.set_tool(tool)
    f = _field(v.doc, "a")
    a = _center(v, 0, f.rect)
    _drag(v, a, a + QPoint(0, 300))
    moved = _field(tab.session.doc, "a").rect
    assert abs(moved.y0 - (f.rect.y0 + 300 / v.zoom)) < 1.5 and abs(moved.x0 - f.rect.x0) < 1.5
    assert tool.selected == (0, f.xref)
    QTest.keyClick(v.viewport(), Qt.Key.Key_Delete)
    assert "a" not in _values(tab.session.doc)
    tab.session.undo()
    assert "a" in _values(tab.session.doc)


def test_fill_text_tool_places_text(win, qtbot, sample_pdf):
    tab, v = _open(win, qtbot, sample_pdf)
    tool = FillTextTool(win)
    win.set_tool(tool)
    p = v.pdf_rect_to_view(0, pymupdf.Rect(100, 500, 101, 501)).topLeft().toPoint()
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, p)
    assert tool.box is not None
    QTest.keyClicks(tool.box.edit, "John Q")
    tool.box.bigger.click()
    assert FillTextTool.fontsize == 14
    QTest.keyClick(tool.box.edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert tool.box is None
    words = [w for w in tab.session.doc[0].get_text("words") if w[4] == "John"]
    assert words and abs(words[0][0] - 100) < 3
    FillTextTool.fontsize = 12.0


def test_mark_tool_places_check(win, qtbot, sample_pdf):
    tab, v = _open(win, qtbot, sample_pdf)
    tool = MarkTool(win, "check")
    win.set_tool(tool)
    p = v.pdf_rect_to_view(0, pymupdf.Rect(400, 400, 401, 401)).topLeft().toPoint()
    QTest.mouseClick(v.viewport(), LEFT, NOMOD, p)
    assert tool.pending is not None and not tab.session.can_undo
    _drag(v, p, p + QPoint(20, 0))  # still draggable before the next click
    QTest.keyClick(v.viewport(), Qt.Key.Key_Return)
    assert tool.pending is None and tab.session.undo_label == "Add Check Mark"
    drawings = tab.session.doc[0].get_drawings()
    assert any(abs(d["rect"].x0 - 413) < 4 for d in drawings)


@pytest.mark.parametrize("kind", ["text", "combo", "radio"])
def test_field_properties_dialog_round_trip(qtbot, kind):
    spec = forms.FieldSpec(kind, "F1", pymupdf.Rect(0, 0, 100, 20), value="one" if kind != "radio" else "Choice1",
                           options=["one", "two"] if kind == "combo" else [])
    dlg = FieldPropertiesDialog(spec)
    qtbot.addWidget(dlg)
    assert dlg.spec() == spec
    dlg.name.setText("Renamed")
    dlg.required.setChecked(True)
    out = dlg.spec()
    assert out.name == "Renamed" and out.flags & forms.REQUIRED
    if kind == "combo":
        dlg.options.entry.setText("three")
        dlg.options.add()
        dlg.selected.setCurrentText("three")
        assert dlg.spec().options == ["one", "two", "three"] and dlg.spec().value == "three"
