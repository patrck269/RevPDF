"""Comment mode: annotation tools, style actions, flatten, Comments panel."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QColorDialog, QFileDialog, QMenu, QToolButton

from revpdf.core.ops import annots
from revpdf.core.ops.annots import Style
from revpdf.settings import settings
from revpdf.ui.dialogs.annot_properties import edit_annot_properties, edit_tool_defaults
from revpdf.ui.tools import annot_tools
from revpdf.ui.tools.annot_tools import AnnotTool, make_tool, set_tool_style, tool_style
from revpdf.ui.tools.select_object import SelectObjectTool, install, selected_annot

PERM = pymupdf.PDF_PERM_ANNOTATE

# (kind, text, icon, tip)
TOOLS = [
    ("note", "Sticky Note", "sticky-note", "Click to place a sticky note"),
    ("highlight", "Highlight", "highlighter", "Drag over text to highlight it"),
    ("underline", "Underline", "underline", "Drag over text to underline it"),
    ("strikeout", "Strikethrough", "strikethrough", "Drag over text to strike it through"),
    ("squiggly", "Squiggly", "waves", "Drag over text to add a squiggly underline"),
    ("textbox", "Text Box", "type", "Drag a box, then type"),
    ("typewriter", "Typewriter", "text-cursor-input", "Click and type text without a box"),
    ("callout", "Callout", "message-square-quote", "Click the point to call out, then drag the text box"),
    ("ink", "Draw", "pencil", "Draw freehand"),
    ("line", "Line", "minus", "Drag to draw a line (Shift: 45° steps)"),
    ("arrow", "Arrow", "move-up-right", "Drag to draw an arrow (Shift: 45° steps)"),
    ("rect", "Rectangle", "square", "Drag to draw a rectangle (Shift: square)"),
    ("ellipse", "Ellipse", "circle", "Drag to draw an ellipse (Shift: circle)"),
    ("polygon", "Polygon", "pentagon", "Click vertices; double-click or Enter finishes"),
    ("polyline", "Polyline", "spline", "Click vertices; double-click or Enter finishes"),
    ("cloud", "Cloud", "cloud", "Click vertices; double-click or Enter finishes"),
    ("stamp", "Stamp", "stamp", "Click to place the chosen stamp"),
    ("caret", "Insert Text", "chevron-up", "Click to mark an insertion point"),
    ("attach", "Attach File", "paperclip", "Click to attach a file"),
]
LABELS = {k: t for k, t, _i, _tip in TOOLS}
ICONS = {k: i for k, _t, i, _tip in TOOLS}
MARKUP_ACTIONS = [("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "Strikethrough")]


class _StampChoice:
    def __init__(self):
        self.stamp: int | tuple[bytes, float] = pymupdf.STAMP_Approved


def pick_stamp_image(parent) -> str | None:
    path, _ = QFileDialog.getOpenFileName(parent, "Custom Stamp Image", "",
                                          "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff)")
    return path or None


def load_stamp_image(path: str) -> tuple[bytes, float]:
    with open(path, "rb") as f:
        data = f.read()
    pix = pymupdf.Pixmap(data)
    return data, pix.height / max(pix.width, 1)


def _style_target(win):
    """('annot', (pno, xref)) for a selected comment, ('tool', kind) for an active comment tool, else None."""
    sel = selected_annot(win)
    if sel is not None:
        return "annot", sel
    tool = win.current_tool()
    if isinstance(tool, AnnotTool):
        return "tool", tool.kind
    return None


def change_style(win, label: str, fn) -> bool:
    """Apply fn(kind, Style) -> Style to the selected comment, or to the active tool's default style."""
    target = _style_target(win)
    if target is None:
        win.status("Select a comment or a comment tool first")
        return False
    if target[0] == "tool":
        kind = target[1]
        set_tool_style(kind, fn(kind, tool_style(kind)))
        win.status(f"Default {LABELS.get(kind, kind)} style updated")
        win.current_tab().view.viewport().update()
        return True
    tab = win.current_tab()
    pno, xref = target[1]
    info = annots.get_annot(tab.session.doc, pno, xref)
    style = annots.read_style(tab.session.doc, pno, xref)
    new = fn(annots.annot_kind(info, style), style)
    return win.run_command(label, lambda d: annots.update_annot(d, pno, xref, style=new))


def _with_color(kind: str, s: Style, c: tuple) -> Style:
    s = Style.from_dict(s.to_dict())
    if kind in annot_tools.TEXT_KINDS:
        s.text_color = c
        if s.stroke is not None:
            s.stroke = c
    else:
        s.stroke = c
    return s


def _with(s: Style, **kw) -> Style:
    return Style.from_dict(kw, base=s)


def register(win) -> None:
    choice = _StampChoice()
    install(win)

    def tool_factory(kind):
        if kind == "stamp":
            return lambda w: make_tool(w, "stamp", stamp=choice.stamp)
        return lambda w: make_tool(w, kind)

    win.make_tool_action("Comment", "Comment", "Select Object", "mouse-pointer-click",
                         lambda w: SelectObjectTool(w), perm=None, tip="Select, move and resize comments")
    tool_actions = {kind: win.make_tool_action("Comment", "Comment", text, ic, tool_factory(kind), perm=PERM, tip=tip)
                    for kind, text, ic, tip in TOOLS}

    # stamp chooser
    stamp_action = tool_actions["stamp"]
    stamp_menu = QMenu("Stamp", win)
    for sid, name in annots.STAMPS:
        a = stamp_menu.addAction(name)
        a.triggered.connect(lambda _c=False, s=sid: choose_stamp(s))
    stamp_menu.addSeparator()
    custom = stamp_menu.addAction("Custom Image…")
    custom.triggered.connect(lambda: choose_custom())
    stamp_action.setMenu(stamp_menu)

    def choose_stamp(stamp) -> None:
        choice.stamp = stamp
        win.set_tool(make_tool(win, "stamp", stamp=stamp))

    def choose_custom() -> None:
        path = pick_stamp_image(win)
        if not path:
            return
        try:
            img = load_stamp_image(path)
        except (OSError, RuntimeError, ValueError) as e:
            win.warn(f"Cannot use {path} as a stamp: {e}")
            return
        choose_stamp(img)

    def stamp_button_popup(mode: str) -> None:
        # the toolbar is refilled on every mode change; give the new stamp button its dropdown arrow
        btn = win.toolbar.widgetForAction(stamp_action) if mode == "Comment" else None
        if isinstance(btn, QToolButton):
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)

    win.mode_changed.connect(stamp_button_popup)

    # style actions
    def pick_color() -> None:
        target = _style_target(win)
        if target is None:
            win.status("Select a comment or a comment tool first")
            return
        c = QColorDialog.getColor(Qt.GlobalColor.red, win, "Comment Color")
        if c.isValid():
            rgb = (round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4))
            change_style(win, "Comment Color", lambda k, s: _with_color(k, s, rgb))

    def popup(values, fmt, apply) -> None:
        menu = QMenu(win)
        for v in values:
            menu.addAction(fmt(v)).triggered.connect(lambda _c=False, x=v: apply(x))
        menu.exec(QCursor.pos())

    def pick_opacity() -> None:
        popup([1.0, 0.75, 0.5, 0.25], lambda v: f"{round(v * 100)}%",
              lambda v: change_style(win, "Comment Opacity", lambda k, s: _with(s, opacity=v)))

    def pick_width() -> None:
        popup([0.5, 1, 2, 3, 4, 6, 8], lambda v: f"{v:g} pt",
              lambda v: change_style(win, "Line Width", lambda k, s: _with(s, width=v)))

    def properties() -> None:
        target = _style_target(win)
        if target is None:
            win.status("Select a comment or a comment tool first")
        elif target[0] == "annot":
            tab = win.current_tab()
            edit_annot_properties(win, tab.view, *target[1])
        else:
            edit_tool_defaults(win, target[1], LABELS.get(target[1], target[1]))

    def delete() -> None:
        tool = win.current_tool()
        if isinstance(tool, SelectObjectTool) and tool.sel is not None:
            tool.delete_selected()
        else:
            win.status("Select a comment to delete")

    def flatten() -> None:
        win.run_command("Flatten Comments", annots.flatten)

    A = win.action
    win.add_action("Comment", "Comment", A("Color…", "palette", None, pick_color,
                                           tip="Color of the selected comment or the current tool"),
                   perm=PERM, separator_before=True)
    win.add_action("Comment", "Comment", A("Opacity", "blend", None, pick_opacity,
                                           tip="Opacity of the selected comment or the current tool"), perm=PERM)
    win.add_action("Comment", "Comment", A("Line Width", "pen-line", None, pick_width,
                                           tip="Line width of the selected comment or the current tool"), perm=PERM)
    win.add_action("Comment", "Comment", A("Properties…", "sliders-horizontal", None, properties,
                                           tip="Properties of the selected comment or the current tool's defaults"),
                   perm=PERM)
    win.add_action("Comment", "Comment", A("Delete Comment", "trash-2", None, delete,
                                           tip="Delete the selected comment (Del)"), perm=PERM)
    win.add_action("Comment", "Comment", A("Flatten Comments", "layers-2", None, flatten,
                                           tip="Merge every comment into the page content"),
                   perm=PERM, separator_before=True)

    # text-selection context menu entries
    def selection_factory(kind, text):
        def make(pno, quads, _txt):
            tab = win.current_tab()
            if tab is None or not quads or not tab.session.can(PERM):
                return None
            session = tab.session

            def run():
                style = tool_style(kind)
                win.run_command(text, lambda d: annots.add_markup(d, pno, kind, quads, style, settings.author),
                                session=session)

            return win.action(text, ICONS[kind], None, run)

        return make

    for kind, text in MARKUP_ACTIONS:
        win.selection_actions.append(selection_factory(kind, text))

    # Comments panel
    from revpdf.ui.panels.comments import CommentsPanel

    win.comments_panel = CommentsPanel(win)
    dock = win.add_dock("Comments", win.comments_panel, Qt.DockWidgetArea.RightDockWidgetArea, "message-square")
    dock.hide()  # like Acrobat: the comment list opens with Comment mode (Window menu toggles it anytime)
    auto = {"shown": False}

    def follow_mode(mode: str) -> None:
        if mode == "Comment" and not dock.isVisible():
            dock.show()
            auto["shown"] = True
        elif mode != "Comment" and auto["shown"]:
            dock.hide()
            auto["shown"] = False

    win.mode_changed.connect(follow_mode)
