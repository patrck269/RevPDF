"""Form filling through MuPDF's built-in JavaScript engine.

The session enables MuPDF JavaScript on every reopen when ``settings.forms_js`` is on;
setting a value through ``pdf_set_text_field_value`` / ``pdf_set_choice_field_value``
then runs the field's keystroke/validate scripts and the document's calculate order.
Widgets are identified by ``(pno, xref)``; never keep Widget objects across commands.
"""
from __future__ import annotations

import pymupdf

from revpdf.core.session import ChangeSet, CommandError
from revpdf.settings import settings

mupdf = pymupdf.mupdf

REJECTED = "The value was rejected by the field's validation script"
TEXT_KINDS = (pymupdf.PDF_WIDGET_TYPE_TEXT,)
CHOICE_KINDS = (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX)
TOGGLE_KINDS = (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON)


def _pdf(doc: pymupdf.Document):
    return pymupdf._as_pdf_document(doc)


def find_widget(page: pymupdf.Page, xref: int) -> pymupdf.Widget:
    """The widget with this xref on the page. Keep ``page`` referenced while using it."""
    for w in page.widgets():
        if w.xref == xref:
            return w
    raise CommandError("The form field no longer exists")


def field_xref(doc: pymupdf.Document, xref: int) -> int:
    """Xref of the terminal field owning widget ``xref`` (the widget itself or its /Parent)."""
    if doc.xref_get_key(xref, "T")[0] == "null":
        kind, val = doc.xref_get_key(xref, "Parent")
        if kind == "xref":
            return int(val.split()[0])
    return xref


def pages_with_annots(doc: pymupdf.Document):
    for pno in range(doc.page_count):
        if doc.xref_get_key(doc.page_xref(pno), "Annots")[0] != "null":
            yield pno


def refresh_appearances(doc: pymupdf.Document) -> None:
    """Regenerate the appearance streams of every changed widget before saving.

    Values set (or calculated) through MuPDF are only drawn once the page is updated.
    """
    for pno in pages_with_annots(doc):
        page = doc[pno]
        mupdf.pdf_update_page(pymupdf._as_pdf_page(page))


def _set_multi_choice(doc: pymupdf.Document, w: pymupdf.Widget, values: list[str]) -> None:
    fx = field_xref(doc, w.xref)
    doc.xref_set_key(fx, "V", "[" + "".join(pymupdf.get_pdf_str(v) for v in values) + "]")
    doc.xref_set_key(fx, "I", "null")
    annot = w._annot.this
    mupdf.pdf_dirty_annot(annot)
    mupdf.pdf_update_annot(annot)


def set_value(doc: pymupdf.Document, pno: int, xref: int, value: str | bool | list[str]) -> ChangeSet:
    page = doc[pno]
    w = find_widget(page, xref)
    if w.field_flags & pymupdf.PDF_FIELD_IS_READ_ONLY:
        raise CommandError("The field is read-only")
    js = settings.forms_js
    kind = w.field_type
    if kind in TEXT_KINDS:
        text = str(value)
        if js:
            if not mupdf.pdf_set_text_field_value(w._annot.this, text):
                raise CommandError(REJECTED)
        else:
            w.field_value = text
            w.update()
    elif kind in CHOICE_KINDS:
        values = [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value)]
        if len(values) > 1:
            _set_multi_choice(doc, w, values)
            if js:
                mupdf.pdf_calculate_form(_pdf(doc))
        elif js:
            if not mupdf.pdf_set_choice_field_value(w._annot.this, values[0] if values else ""):
                raise CommandError(REJECTED)
        else:
            w.field_value = values[0] if values else ""
            w.update()
    elif kind in TOGGLE_KINDS:
        on = value if isinstance(value, bool) else value not in ("", "Off")
        w.field_value = bool(on)
        w.update()
        if js:
            mupdf.pdf_calculate_form(_pdf(doc))
    else:
        raise CommandError("This kind of field has no value to set")
    refresh_appearances(doc)
    return ChangeSet(pages=None, fields=True)


def press_button(doc: pymupdf.Document, pno: int, xref: int) -> ChangeSet:
    """Run a push button's action (mouse down + up), which executes its JavaScript."""
    if not settings.forms_js:
        raise CommandError("Form JavaScript is turned off in Preferences")
    page = doc[pno]
    w = find_widget(page, xref)
    annot = w._annot.this
    mupdf.pdf_annot_event_down(annot)
    mupdf.pdf_annot_event_up(annot)
    refresh_appearances(doc)
    return ChangeSet(pages=None, fields=True)


def reset(doc: pymupdf.Document) -> ChangeSet:
    """Reset every field to its default value (/DV, or empty/Off without one)."""
    pdf = _pdf(doc)
    done: set[int] = set()
    for pno in pages_with_annots(doc):
        page = doc[pno]
        for w in page.widgets():
            fx = field_xref(doc, w.xref)
            if fx not in done:
                done.add(fx)
                mupdf.pdf_field_reset(pdf, mupdf.pdf_new_indirect(pdf, fx, 0))
    if settings.forms_js:
        mupdf.pdf_calculate_form(pdf)
    refresh_appearances(doc)
    return ChangeSet(pages=None, fields=True)
