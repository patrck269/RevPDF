"""AcroForm field authoring: add, update, move, delete, flatten, list.

Rects are in unrotated PDF space (``Widget.rect`` uses the same space as annotations).
Radio buttons sharing a name form one group; each button's export value is its on-state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

from revpdf.core.ops.formjs import field_xref, find_widget, pages_with_annots
from revpdf.core.session import ChangeSet, CommandError

mupdf = pymupdf.mupdf

KIND_TYPES = {
    "text": pymupdf.PDF_WIDGET_TYPE_TEXT,
    "checkbox": pymupdf.PDF_WIDGET_TYPE_CHECKBOX,
    "radio": pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON,
    "combo": pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
    "list": pymupdf.PDF_WIDGET_TYPE_LISTBOX,
    "button": pymupdf.PDF_WIDGET_TYPE_BUTTON,
    "signature": pymupdf.PDF_WIDGET_TYPE_SIGNATURE,
}
TYPE_KINDS = {v: k for k, v in KIND_TYPES.items()}
KIND_LABELS = {
    "text": "Text Field", "checkbox": "Check Box", "radio": "Radio Button", "combo": "Dropdown",
    "list": "List Box", "button": "Button", "signature": "Signature",
}
NAME_PREFIX = {
    "text": "Text", "checkbox": "Check Box", "radio": "Group", "combo": "Dropdown",
    "list": "List Box", "button": "Button", "signature": "Signature",
}

READ_ONLY = pymupdf.PDF_FIELD_IS_READ_ONLY
REQUIRED = pymupdf.PDF_FIELD_IS_REQUIRED
MULTILINE = pymupdf.PDF_TX_FIELD_IS_MULTILINE
PASSWORD = pymupdf.PDF_TX_FIELD_IS_PASSWORD
COMB = pymupdf.PDF_TX_FIELD_IS_COMB
EDITABLE = pymupdf.PDF_CH_FIELD_IS_EDIT
MULTI_SELECT = pymupdf.PDF_CH_FIELD_IS_MULTI_SELECT

# FieldSpec.scripts key -> Widget attribute
SCRIPT_ATTRS = {
    "action": "script",
    "calc": "script_calc",
    "format": "script_format",
    "validate": "script_change",
    "keystroke": "script_stroke",
}
# field-level (/AA) scripts: FieldSpec.scripts key -> trigger name
AA_KEYS = {"calc": "C", "format": "F", "validate": "V", "keystroke": "K"}
TYPE_FLAGS = {
    "radio": pymupdf.mupdf.PDF_BTN_FIELD_IS_RADIO,
    "combo": pymupdf.mupdf.PDF_CH_FIELD_IS_COMBO,
    "button": pymupdf.mupdf.PDF_BTN_FIELD_IS_PUSHBUTTON,
}
BUTTON_KINDS = ("checkbox", "radio", "button")


@dataclass
class FieldSpec:
    kind: str
    name: str = ""
    rect: pymupdf.Rect = field(default_factory=lambda: pymupdf.Rect(0, 0, 0, 0))
    label: str = ""  # tooltip (/TU)
    value: str = ""  # text: value; combo/list: selected option; checkbox: "Yes" = checked; radio: export value
    options: list[str] = field(default_factory=list)
    flags: int = 0
    maxlen: int = 0
    fontsize: float = 0
    text_color: tuple = (0, 0, 0)
    fill_color: tuple | None = None
    border_color: tuple | None = (0, 0, 0)
    border_width: float = 1
    caption: str = ""
    scripts: dict[str, str] = field(default_factory=dict)


@dataclass
class FieldInfo:
    pno: int
    xref: int
    name: str
    kind: str
    rect: pymupdf.Rect
    value: str | list[str]
    flags: int
    label: str
    options: list[str]
    on_state: str | None
    fontsize: float = 0
    maxlen: int = 0


def kind_of(field_type: int) -> str:
    try:
        return TYPE_KINDS[field_type]
    except KeyError:
        raise CommandError("Unsupported form field type") from None


def _pdf(doc):
    return pymupdf._as_pdf_document(doc)


def page_fields(page: pymupdf.Page, pno: int) -> list[FieldInfo]:
    out = []
    for w in page.widgets():
        kind = TYPE_KINDS.get(w.field_type)
        if kind is None:
            continue
        on = on_state(w, "Yes") if kind in ("checkbox", "radio") else None
        value = w.field_value
        if value is None:
            value = ""
        options = [str(o[0]) if isinstance(o, (list, tuple)) else str(o) for o in (w.choice_values or [])]
        out.append(FieldInfo(pno, w.xref, w.field_name or "", kind, pymupdf.Rect(w.rect), value,
                             w.field_flags or 0, w.field_label or "", options, on,
                             w.text_fontsize or 0, w.text_maxlen or 0))
    return out


def on_state(w: pymupdf.Widget, default: str) -> str:
    """Decoded on-state name of a check box/radio button (PyMuPDF returns it #-escaped)."""
    on = w.on_state()
    if not isinstance(on, str):
        return default
    raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), on.encode("latin-1", "replace"))
    return raw.decode("utf-8", "replace")


def list_fields(doc: pymupdf.Document) -> list[FieldInfo]:
    out: list[FieldInfo] = []
    for pno in pages_with_annots(doc):
        out.extend(page_fields(doc[pno], pno))
    return out


def field_names(doc: pymupdf.Document) -> dict[str, str]:
    """Field name -> kind for every field in the document."""
    return {f.name: f.kind for f in list_fields(doc)}


def default_name(doc: pymupdf.Document, kind: str) -> str:
    used = field_names(doc)
    prefix = NAME_PREFIX[kind]
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    return f"{prefix}{n}"


def find_field(doc: pymupdf.Document, pno: int, name: str) -> int | None:
    """Xref of the newest widget named ``name`` on page ``pno``."""
    xrefs = [f.xref for f in page_fields(doc[pno], pno) if f.name == name]
    return max(xrefs) if xrefs else None


def spec_of(doc: pymupdf.Document, pno: int, xref: int) -> FieldSpec:
    page = doc[pno]
    w = find_widget(page, xref)
    kind = kind_of(w.field_type)
    value = w.field_value
    if kind == "checkbox":
        value = "" if value in (False, "Off", None, "") else "Yes"
    elif kind == "radio":
        value = on_state(w, "")
    elif isinstance(value, (list, tuple)):
        value = str(value[0]) if value else ""
    else:
        value = "" if value is None else str(value)
    scripts = {"action": w.script} if w.script else {}
    fx = field_xref(doc, xref)
    for key, trig in AA_KEYS.items():
        s = _read_script(doc, xref, trig) or (_read_script(doc, fx, trig) if fx != xref else None)
        if s:
            scripts[key] = s
    return FieldSpec(
        kind=kind,
        name=w.field_name or "",
        rect=pymupdf.Rect(w.rect),
        label=w.field_label or "",
        value=value,
        options=[str(o[0]) if isinstance(o, (list, tuple)) else str(o) for o in (w.choice_values or [])],
        flags=w.field_flags or 0,
        maxlen=w.text_maxlen or 0,
        fontsize=w.text_fontsize or 0,
        text_color=tuple(w.text_color) if w.text_color else (0, 0, 0),
        fill_color=tuple(w.fill_color) if w.fill_color else None,
        border_color=tuple(w.border_color) if w.border_color else None,
        border_width=w.border_width or 0,
        caption=w.button_caption or "",
        scripts=scripts,
    )


def _read_script(doc: pymupdf.Document, xref: int, trigger: str) -> str | None:
    if doc.xref_get_key(xref, f"AA/{trigger}/S")[1] != "/JavaScript":
        return None
    kind, val = doc.xref_get_key(xref, f"AA/{trigger}/JS")
    if kind == "string":
        return val
    if kind == "xref":
        return doc.xref_stream(int(val.split()[0])).decode("utf-8", "replace")
    return None


def _write_field_keys(doc: pymupdf.Document, w: pymupdf.Widget, spec: FieldSpec) -> None:
    """Write field-level entries on the terminal field object.

    PyMuPDF puts every new widget under its own parent field and ``Widget.update`` skips
    field-level keys (name, tooltip, flags, /DA, /MaxLen, /Opt, /AA) for such kid widgets.
    """
    xref = w.xref
    fx = field_xref(doc, xref)
    S = pymupdf.get_pdf_str
    doc.xref_set_key(fx, "T", S(spec.name))
    doc.xref_set_key(fx, "TU", S(spec.label) if spec.label else "null")
    doc.xref_set_key(fx, "Ff", str(int(spec.flags) | TYPE_FLAGS.get(spec.kind, 0)))
    if spec.kind == "text":
        doc.xref_set_key(fx, "MaxLen", str(int(spec.maxlen)) if spec.maxlen else "null")
    if spec.kind in ("combo", "list"):
        doc.xref_set_key(fx, "Opt", "[" + "".join(S(o) for o in spec.options) + "]")
    # the value entered while authoring is also the default that Reset Form restores
    if spec.kind in ("text", "combo", "list"):
        doc.xref_set_key(fx, "DV", S(spec.value) if spec.value else "null")
    elif spec.kind == "checkbox":
        doc.xref_set_key(fx, "DV", "/Yes" if spec.value not in ("", "Off") else "/Off")
    if spec.kind not in ("checkbox", "radio"):
        r, g, b = (tuple(spec.text_color) + (0, 0, 0))[:3] if spec.text_color else (0, 0, 0)
        font = getattr(w, "text_font", None) or "Helv"
        doc.xref_set_key(fx, "DA", S(f"{r:g} {g:g} {b:g} rg /{font} {float(spec.fontsize or 0):g} Tf"))
    if spec.kind not in BUTTON_KINDS:
        for key, trig in AA_KEYS.items():
            js = spec.scripts.get(key)
            if fx != xref:
                doc.xref_set_key(xref, f"AA/{trig}", "null")
            doc.xref_set_key(fx, f"AA/{trig}", f"<</S/JavaScript/JS {S(js)}>>" if js else "null")
        if spec.scripts.get("calc"):
            _add_to_calc_order(doc, fx)


def _add_to_calc_order(doc: pymupdf.Document, fx: int) -> None:
    cat = doc.pdf_catalog()
    kind, val = doc.xref_get_key(cat, "AcroForm/CO")
    refs = re.findall(r"(\d+)\s+0\s+R", val) if kind == "array" else []
    if str(fx) not in refs:
        refs.append(str(fx))
        doc.xref_set_key(cat, "AcroForm/CO", "[" + " ".join(f"{r} 0 R" for r in refs) + "]")


def _apply_spec(w: pymupdf.Widget, spec: FieldSpec) -> None:
    w.field_name = spec.name
    w.field_label = spec.label or None
    w.rect = pymupdf.Rect(spec.rect)
    w.field_flags = int(spec.flags)
    w.text_fontsize = float(spec.fontsize or 0)
    w.text_color = tuple(spec.text_color) if spec.text_color else (0, 0, 0)
    w.fill_color = tuple(spec.fill_color) if spec.fill_color else None
    w.border_color = tuple(spec.border_color) if spec.border_color else None
    w.border_width = float(spec.border_width or 0)
    for key, attr in SCRIPT_ATTRS.items():
        if spec.kind in BUTTON_KINDS and key != "action":
            continue
        setattr(w, attr, spec.scripts.get(key) or None)
    if spec.kind == "text":
        w.text_maxlen = int(spec.maxlen or 0)
        w.field_value = spec.value
    elif spec.kind in ("combo", "list"):
        w.choice_values = list(spec.options)
        editable = spec.kind == "combo" and spec.flags & EDITABLE
        w.field_value = spec.value if (spec.value in spec.options or editable) else ""
    elif spec.kind == "checkbox":
        w.field_value = spec.value not in ("", "Off")
    elif spec.kind == "button":
        w.button_caption = spec.caption or None


def _validate_rect(spec: FieldSpec) -> None:
    r = pymupdf.Rect(spec.rect)
    if r.is_empty or r.is_infinite or r.width < 1 or r.height < 1:
        raise CommandError("The field rectangle is empty")


def add_field(doc: pymupdf.Document, pno: int, spec: FieldSpec) -> ChangeSet:
    if spec.kind not in KIND_TYPES:
        raise CommandError(f"Unknown field kind {spec.kind!r}")
    if not 0 <= pno < doc.page_count:
        raise CommandError("Page out of range")
    _validate_rect(spec)
    if not spec.name:
        spec.name = default_name(doc, spec.kind)
    existing = field_names(doc).get(spec.name)
    if existing is not None and not (spec.kind == "radio" and existing == "radio"):
        raise CommandError(f"A field named \u201c{spec.name}\u201d already exists")
    page = doc[pno]
    w = pymupdf.Widget()
    w.field_type = KIND_TYPES[spec.kind]
    _apply_spec(w, spec)
    placeholder = ""
    if spec.kind == "radio":
        # PyMuPDF writes the export value as a raw name: create with a plain one, rename after
        n = len([f for f in list_fields(doc) if f.name == spec.name]) + 1
        used = {f.on_state for f in list_fields(doc) if f.name == spec.name}
        while f"Choice{n}" in used:
            n += 1
        placeholder = f"Choice{n}"
        w.field_value = placeholder
    page.add_widget(w)
    _write_field_keys(doc, w, spec)
    if spec.kind == "radio":
        _radio_off(doc, w.xref)
        if spec.value and spec.value != placeholder:
            _rename_on_state(doc, w.xref, placeholder, spec.value)
    return ChangeSet(pages=frozenset({pno}), fields=True)


def _radio_off(doc: pymupdf.Document, xref: int) -> None:
    """New radio buttons start unselected (PyMuPDF may switch the first one on)."""
    doc.xref_set_key(xref, "AS", "/Off")
    fx = field_xref(doc, xref)
    kids = _kids(doc, fx)
    if not any(doc.xref_get_key(k, "AS")[1] not in ("/Off", "null") for k in kids if k != xref):
        doc.xref_set_key(fx, "V", "/Off")


def _kids(doc: pymupdf.Document, xref: int) -> list[int]:
    kind, val = doc.xref_get_key(xref, "Kids")
    if kind != "array":
        return []
    return [int(n) for n in re.findall(r"(\d+)\s+0\s+R", val)]


def _pdf_name(s: str) -> str:
    out = []
    for b in s.encode("utf-8"):
        c = chr(b)
        if b < 0x21 or b > 0x7E or c in "#()<>[]{}/%":
            out.append(f"#{b:02X}")
        else:
            out.append(c)
    return "/" + "".join(out)


def _rename_on_state(doc: pymupdf.Document, xref: int, old: str, new: str) -> None:
    old_n, new_n = _pdf_name(old), _pdf_name(new)
    pat = re.compile(re.escape(old_n) + r"(?=[\s/<>\[\]()]|$)")
    for key in ("AP/N", "AP/D"):
        kind, val = doc.xref_get_key(xref, key)
        if kind == "dict":
            doc.xref_set_key(xref, key, pat.sub(lambda _m: new_n, val))
    # xref_get_key decodes single names ("/A B") but keeps #-escapes inside dict strings
    if doc.xref_get_key(xref, "AS")[1] == "/" + old:
        doc.xref_set_key(xref, "AS", new_n)
        fx = field_xref(doc, xref)
        if doc.xref_get_key(fx, "V")[1] == "/" + old:
            doc.xref_set_key(fx, "V", new_n)


def update_field(doc: pymupdf.Document, pno: int, xref: int, spec: FieldSpec) -> ChangeSet:
    _validate_rect(spec)
    page = doc[pno]
    w = find_widget(page, xref)
    kind = kind_of(w.field_type)
    if spec.kind != kind:
        raise CommandError("A field's type cannot be changed")
    if not spec.name:
        raise CommandError("The field needs a name")
    fx = field_xref(doc, xref)
    if spec.name != (w.field_name or ""):
        for f in list_fields(doc):
            if f.name == spec.name and field_xref(doc, f.xref) != fx:
                raise CommandError(f"A field named \u201c{spec.name}\u201d already exists")
    was_on = False
    export = None
    if kind == "radio":
        was_on = w.field_value not in (False, "Off", None, "")
        old = on_state(w, "Choice1")
        export = spec.value or old
        if export != old:
            _rename_on_state(doc, xref, old, export)
            w = find_widget(page, xref)
    clear_text = kind == "text" and not spec.value and w.field_value
    _apply_spec(w, spec)
    _write_field_keys(doc, w, spec)
    if kind == "radio":
        w.field_value = export if was_on else False
    w.update()
    annot = w._annot.this
    if clear_text:
        mupdf.pdf_set_field_value(_pdf(doc), mupdf.pdf_annot_obj(annot), "", 1)
    mupdf.pdf_dirty_annot(annot)
    mupdf.pdf_update_annot(annot)
    return ChangeSet(pages=frozenset({pno}), fields=True)


def rename_field(doc: pymupdf.Document, pno: int, xref: int, name: str) -> ChangeSet:
    spec = spec_of(doc, pno, xref)
    spec.name = name
    return update_field(doc, pno, xref, spec)


def move_field(doc: pymupdf.Document, pno: int, xref: int, rect: pymupdf.Rect) -> ChangeSet:
    r = pymupdf.Rect(rect)
    if r.is_empty or r.width < 1 or r.height < 1:
        raise CommandError("The field rectangle is empty")
    page = doc[pno]
    w = find_widget(page, xref)
    w.rect = r
    if w.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON and w.field_value in (False, "Off", None, ""):
        w.field_value = False  # PyMuPDF treats the string "Off" as "switch on"
    w.update()
    return ChangeSet(pages=frozenset({pno}), fields=True)


def delete_field(doc: pymupdf.Document, pno: int, xref: int) -> ChangeSet:
    page = doc[pno]
    w = find_widget(page, xref)
    page.delete_widget(w)
    return ChangeSet(pages=frozenset({pno}), fields=True)


def flatten(doc: pymupdf.Document) -> ChangeSet:
    """Turn every field's appearance into page content and remove the form."""
    doc.bake(annots=False, widgets=True)
    return ChangeSet(pages=None, fields=True)
