"""Forms: fill fields in the Hand tool; Forms mode authors, resets and flattens fields."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt

from revpdf.core.ops import forms, formjs
from revpdf.ui.panels.fields import FieldsPanel
from revpdf.ui.tools.form_fill import FormFiller
from revpdf.ui.tools.form_tools import AddFieldTool, FieldSelectTool

ADD_TOOLS = [
    ("text", "&Text Field", "text-cursor-input"),
    ("checkbox", "&Check Box", "square-check"),
    ("radio", "&Radio Button", "circle-dot"),
    ("combo", "&Dropdown", "square-chevron-down"),
    ("list", "&List Box", "list"),
    ("button", "&Button", "rectangle-ellipsis"),
    ("signature", "&Signature Field", "signature"),
]


def _select_tool(win) -> FieldSelectTool | None:
    tool = win.current_tool()
    return tool if isinstance(tool, FieldSelectTool) else None


def _has_selection(win) -> bool:
    tool = _select_tool(win)
    return tool is not None and tool.selected_field() is not None


def _has_fields(tab) -> bool:
    return tab is not None and bool(tab.session.doc.is_form_pdf)


def register(win) -> None:
    A = win.action
    win.form_filler = FormFiller(win)

    # authoring tools (Forms mode)
    win.make_tool_action("Forms", "Forms", "Se&lect Fields", "square-mouse-pointer", FieldSelectTool,
                         perm=pymupdf.PDF_PERM_MODIFY, tip="Select, move, resize and delete form fields")
    for kind, text, icon in ADD_TOOLS:
        win.make_tool_action("Forms", "Forms/&Add Field", text, icon, lambda w, k=kind: AddFieldTool(w, k),
                             perm=pymupdf.PDF_PERM_MODIFY,
                             tip=f"Add a {forms.KIND_LABELS[kind].lower()}: drag a rectangle on the page")

    def properties():
        tool = _select_tool(win)
        if tool is not None:
            tool.properties()

    def delete():
        tool = _select_tool(win)
        if tool is not None:
            tool.delete()

    selected = lambda tab: tab is not None and _has_selection(win)  # noqa: E731
    win.add_action("Forms", "Forms", A("Field &Properties…", "sliders-horizontal", None, properties),
                   perm=pymupdf.PDF_PERM_MODIFY, separator_before=True, enabled_when=selected)
    win.add_action("Forms", "Forms", A("&Delete Field", "trash-2", None, delete),
                   perm=pymupdf.PDF_PERM_MODIFY, enabled_when=selected)

    hl = A("&Highlight Fields", "highlighter", None, None, checkable=True,
           tip="Shade fillable form fields")
    hl.setChecked(win.form_filler.highlight)
    hl.toggled.connect(win.form_filler.set_highlight)
    win.add_action("Forms", "Forms", hl, needs_doc=False, separator_before=True)

    def reset():
        win.run_command("Reset Form", formjs.reset)

    def flatten():
        win.run_command("Flatten Form", forms.flatten)

    win.add_action("Forms", "Forms", A("&Reset Form", "eraser", None, reset, tip="Restore every field's default value"),
                   perm=pymupdf.PDF_PERM_FORM, enabled_when=_has_fields)
    win.add_action("Forms", "Forms", A("&Flatten Form", "layers-2", None, flatten,
                                       tip="Turn fields into ordinary page content"),
                   perm=pymupdf.PDF_PERM_MODIFY, enabled_when=_has_fields)

    win.fields_panel = FieldsPanel(win)
    dock = win.add_dock("Fields", win.fields_panel, Qt.DockWidgetArea.LeftDockWidgetArea, "text-cursor-input")
    empty = {"value": True, "hidden": None}

    def sync_dock() -> None:
        """The Fields tab appears for documents with fields and in Forms mode."""
        hidden = empty["value"] and win.current_mode() != "Forms"
        if hidden == empty["hidden"]:
            return
        empty["hidden"] = hidden
        dock.setProperty("hidden_empty", hidden)
        if hidden:
            dock.hide()
        elif not dock.isVisible() and win.thumbnails_panel.isVisible():
            dock.show()

    def fields_empty(is_empty: bool) -> None:
        empty["value"] = is_empty
        sync_dock()

    win.fields_panel.emptiness_changed.connect(fields_empty)
    fields_empty(True)

    def mode_changed(mode: str) -> None:
        sync_dock()
        if mode == "Forms" and dock.isVisible():
            dock.raise_()
        editing = getattr(win.current_tool(), "edits_forms", False)
        tab = win.current_tab()
        if mode == "Forms" and not editing and tab is not None and tab.session.can(pymupdf.PDF_PERM_MODIFY):
            win.set_tool(FieldSelectTool(win))
        elif mode != "Forms" and editing:
            win.set_tool(None)

    win.mode_changed.connect(mode_changed)
    win.tool_changed.connect(lambda _tool: win.refresh_actions())
