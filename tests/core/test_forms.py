import os

import pymupdf
import pytest

from revpdf.core.ops import forms, formjs
from revpdf.core.session import CommandError, DocumentSession
from revpdf.settings import Settings


def _open(path):
    return DocumentSession.open(path, lambda: None)


def _values(path):
    d = pymupdf.open(path)
    try:
        return {w.field_name: w.field_value for p in d for w in p.widgets()}
    finally:
        d.close()


def _xref(doc, name):
    return next(f.xref for f in forms.list_fields(doc) if f.name == name)


@pytest.fixture
def js_off(monkeypatch):
    monkeypatch.setattr(Settings, "forms_js", property(lambda self: False))


def test_set_value_runs_calculation(form_pdf, tmp_path):
    s = _open(form_pdf)
    try:
        s.execute("Fill", lambda d: formjs.set_value(d, 0, _xref(d, "a"), "40"))
        out = str(tmp_path / "out.pdf")
        s.save(out)
    finally:
        s.close()
    vals = _values(out)
    assert vals["a"] == "40" and vals["total"] == "42"


def test_set_value_without_js_skips_calculation(form_pdf, tmp_path, js_off):
    s = _open(form_pdf)
    try:
        s.execute("Fill", lambda d: formjs.set_value(d, 0, _xref(d, "a"), "40"))
        out = str(tmp_path / "out.pdf")
        s.save(out)
    finally:
        s.close()
    vals = _values(out)
    assert vals["a"] == "40" and vals["total"] == "3"


def test_validation_rejects_value_and_leaves_file(form_pdf):
    s = _open(form_pdf)
    try:
        spec = forms.FieldSpec("text", "v", pymupdf.Rect(300, 72, 450, 96), scripts={"validate": "event.rc = false;"})
        s.execute("Add", lambda d: forms.add_field(d, 0, spec))
        size = os.path.getsize(s.work)
        with pytest.raises(CommandError, match="rejected"):
            s.execute("Fill", lambda d: formjs.set_value(d, 0, _xref(d, "v"), "zz"))
        assert os.path.getsize(s.work) == size
        assert _values(s.work)["v"] in ("", None)
    finally:
        s.close()


def test_checkbox_toggle_and_reset(form_pdf):
    s = _open(form_pdf)
    try:
        s.execute("Check", lambda d: formjs.set_value(d, 0, _xref(d, "agree"), True))
        assert _values(s.work)["agree"] == "Yes"
        s.execute("Fill", lambda d: formjs.set_value(d, 0, _xref(d, "a"), "40"))
        s.execute("Reset", formjs.reset)
        vals = _values(s.work)
        assert vals["agree"] in ("Off", "") and vals["a"] == ""
        assert s.doc.xref_get_key(_xref(s.doc, "agree"), "AS")[1] == "/Off"
        # authored values are the defaults Reset Form restores
        spec = forms.FieldSpec("text", "d", pymupdf.Rect(300, 72, 450, 96), value="dflt")
        s.execute("Add", lambda d: forms.add_field(d, 0, spec))
        s.execute("Fill", lambda d: formjs.set_value(d, 0, _xref(d, "d"), "other"))
        s.execute("Reset", formjs.reset)
        assert _values(s.work)["d"] == "dflt"
    finally:
        s.close()


@pytest.mark.parametrize("kind,ftype", list(forms.KIND_TYPES.items()))
def test_each_kind_creates_matching_widget(sample_pdf, kind, ftype):
    s = _open(sample_pdf)
    try:
        spec = forms.FieldSpec(kind, rect=pymupdf.Rect(100, 500, 250, 530), options=["one", "two"])
        s.execute("Add", lambda d: forms.add_field(d, 1, spec))
        d = pymupdf.open(s.work)
        ws = list(d[1].widgets())
        assert [w.field_type for w in ws] == [ftype]
        assert ws[0].field_name == forms.NAME_PREFIX[kind] + "1"
        assert ws[0].rect == pymupdf.Rect(100, 500, 250, 530)
        d.close()
    finally:
        s.close()


def test_default_names_and_duplicates(sample_pdf):
    s = _open(sample_pdf)
    try:
        for y in (100, 140):
            s.execute("Add", lambda d, y=y: forms.add_field(d, 0, forms.FieldSpec("text", rect=pymupdf.Rect(300, y, 400, y + 20))))
        assert sorted(f.name for f in forms.list_fields(s.doc)) == ["Text1", "Text2"]
        with pytest.raises(CommandError, match="already exists"):
            s.execute("Add", lambda d: forms.add_field(d, 0, forms.FieldSpec("text", "Text1", pymupdf.Rect(300, 200, 400, 220))))
    finally:
        s.close()


def test_radio_group_is_exclusive(sample_pdf):
    s = _open(sample_pdf)
    try:
        for i in range(2):
            spec = forms.FieldSpec("radio", "grp", pymupdf.Rect(300, 100 + i * 30, 314, 114 + i * 30))
            s.execute("Add", lambda d, spec=spec: forms.add_field(d, 0, spec))
        fs = forms.list_fields(s.doc)
        assert [f.on_state for f in fs] == ["Choice1", "Choice2"]
        assert all(f.value == "Off" for f in fs)
        s.execute("Pick", lambda d: formjs.set_value(d, 0, fs[1].xref, True))
        assert s.doc.xref_get_key(fs[0].xref, "AS")[1] == "/Off"
        assert s.doc.xref_get_key(fs[1].xref, "AS")[1] == "/Choice2"
        # selecting the other button switches the first one off
        s.execute("Pick", lambda d: formjs.set_value(d, 0, fs[0].xref, True))
        assert s.doc.xref_get_key(fs[0].xref, "AS")[1] == "/Choice1"
        assert s.doc.xref_get_key(fs[1].xref, "AS")[1] == "/Off"
        s.execute("Pick", lambda d: formjs.set_value(d, 0, fs[1].xref, True))
        # moving an unselected radio keeps it unselected
        s.execute("Move", lambda d: forms.move_field(d, 0, fs[0].xref, pymupdf.Rect(320, 100, 334, 114)))
        assert s.doc.xref_get_key(fs[0].xref, "AS")[1] == "/Off"
        assert s.doc.xref_get_key(fs[1].xref, "AS")[1] == "/Choice2"
    finally:
        s.close()


def test_update_move_delete_field(form_pdf):
    s = _open(form_pdf)
    try:
        x = _xref(s.doc, "a")
        spec = forms.spec_of(s.doc, 0, x)
        assert spec.kind == "text" and spec.value == "1"
        spec.name = "alpha"
        spec.label = "First value"
        spec.flags |= forms.REQUIRED
        spec.scripts["format"] = 'AFNumber_Format(2, 0, 0, 0, "", true);'
        s.execute("Props", lambda d: forms.update_field(d, 0, x, spec))
        again = forms.spec_of(s.doc, 0, x)
        assert again.name == "alpha" and again.label == "First value"
        assert again.flags & forms.REQUIRED and "AFNumber_Format" in again.scripts["format"]
        s.execute("Move", lambda d: forms.move_field(d, 0, x, pymupdf.Rect(300, 300, 400, 330)))
        assert forms.spec_of(s.doc, 0, x).rect == pymupdf.Rect(300, 300, 400, 330)
        s.execute("Delete", lambda d: forms.delete_field(d, 0, x))
        assert "alpha" not in {f.name for f in forms.list_fields(s.doc)}
    finally:
        s.close()


def test_update_choice_button_and_radio_export(sample_pdf):
    s = _open(sample_pdf)
    try:
        specs = [forms.FieldSpec("combo", "c", pymupdf.Rect(100, 100, 250, 120), options=["a", "b"]),
                 forms.FieldSpec("button", "btn", pymupdf.Rect(100, 150, 180, 175), caption="Go"),
                 forms.FieldSpec("radio", "r", pymupdf.Rect(100, 200, 114, 214))]
        for spec in specs:
            s.execute("Add", lambda d, spec=spec: forms.add_field(d, 0, spec))
        xr = {f.name: f.xref for f in forms.list_fields(s.doc)}
        c = forms.spec_of(s.doc, 0, xr["c"])
        c.options = ["x", "y", "z"]
        c.value = "y"
        c.flags |= forms.EDITABLE
        c.fontsize = 9
        s.execute("Props", lambda d: forms.update_field(d, 0, xr["c"], c))
        b = forms.spec_of(s.doc, 0, xr["btn"])
        b.caption = "Submit"
        s.execute("Props", lambda d: forms.update_field(d, 0, xr["btn"], b))
        r = forms.spec_of(s.doc, 0, xr["r"])
        assert r.value == "Choice1"
        r.value = "Yes please"
        s.execute("Props", lambda d: forms.update_field(d, 0, xr["r"], r))
        s.execute("Pick", lambda d: formjs.set_value(d, 0, xr["r"], True))
        d = pymupdf.open(s.work)
        c2, b2, r2 = (forms.spec_of(d, 0, xr[n]) for n in ("c", "btn", "r"))
        assert c2.options == ["x", "y", "z"] and c2.value == "y" and c2.flags & forms.EDITABLE and c2.fontsize == 9
        assert b2.caption == "Submit"
        assert r2.value == "Yes please" and d.xref_get_key(xr["r"], "AS")[1] == "/Yes please"
        d.close()
        # renaming the export value of a selected button keeps it selected
        r2.value = "No (thanks)"
        s.execute("Props", lambda doc: forms.update_field(doc, 0, xr["r"], r2))
        d = pymupdf.open(s.work)
        assert forms.spec_of(d, 0, xr["r"]).value == "No (thanks)"
        assert d.xref_get_key(xr["r"], "AS")[1] == "/No (thanks)"
        d.close()
    finally:
        s.close()


def test_press_button_runs_script_and_multi_select(form_pdf):
    s = _open(form_pdf)
    try:
        btn = forms.FieldSpec("button", "go", pymupdf.Rect(300, 72, 380, 96), caption="Go",
                              scripts={"action": 'this.getField("b").value = "7";'})
        lst = forms.FieldSpec("list", "pick", pymupdf.Rect(300, 120, 400, 180), options=["x", "y", "z"],
                              flags=forms.MULTI_SELECT)
        for spec in (btn, lst):
            s.execute("Add", lambda d, spec=spec: forms.add_field(d, 0, spec))
        s.execute("Press", lambda d: formjs.press_button(d, 0, _xref(d, "go")))
        vals = _values(s.work)
        assert vals["b"] == "7" and vals["total"] == "8"
        s.execute("Pick", lambda d: formjs.set_value(d, 0, _xref(d, "pick"), ["x", "z"]))
        d = pymupdf.open(s.work)
        assert d.xref_get_key(formjs.field_xref(d, _xref(d, "pick")), "V")[1] == "[(x)(z)]"
        d.close()
    finally:
        s.close()


def test_flatten_bakes_values(form_pdf):
    s = _open(form_pdf)
    try:
        s.execute("Fill", lambda d: formjs.set_value(d, 0, _xref(d, "a"), "40"))
        s.execute("Flatten", forms.flatten)
        page = s.doc[0]
        assert list(page.widgets()) == []
        text = page.get_text()
        assert "40" in text and "42" in text
    finally:
        s.close()
