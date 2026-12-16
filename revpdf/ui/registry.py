"""Feature plug-in surface: milestones add UI here without editing shared files.

A feature module under ``revpdf.ui.features`` defines ``register(win)``.
MainWindow API used by features:

    win.action(text, icon_name=None, shortcut=None, triggered=None, checkable=False, tip=None) -> QAction
    win.add_action(mode, menu, action, *, needs_doc=True, perm=None, separator_before=False,
                   enabled_when=None)      # menu "Tools/Convert" = submenu path; mode/menu may be None
    win.make_tool_action(mode, menu, text, icon_name, factory, shortcut=None, perm=None) -> QAction
    win.add_dock(title, widget, area, icon) -> QDockWidget
    win.current_tab() -> DocumentTab | None    # .session, .view, .stack, .find_bar
    win.tabs_list() -> list[DocumentTab]
    win.set_tool(tool | None)                  # None -> default HandTool
    win.current_tool() -> Tool
    win.run_command(label, fn, session=None) -> bool
    win.run_long(title, fn: Callable[[ProgressFn], T]) -> T | None
    win.open_bytes(data, title) ; win.open_path(path)
    win.warn(text) ; win.info(text) ; win.status(text, ms=5000)
    win.refresh_actions()                       # re-evaluate enabled state
Hooks (set by features): win.form_click_handler, win.annot_click_handler
(callables (view, pno, pt, ev) -> bool, consulted by HandTool on left press, forms first),
win.hover_cursors: list[Callable[[view, pno, pt], Qt.CursorShape | None]] (HandTool hover), and
win.selection_actions: list[Callable[[pno, quads, text], QAction | None]] (text-selection context menu).
View overlays: win.overlay_painters: list[Callable[[QPainter, PdfView], None]], shared by every tab's
PdfView, painted in scene coordinates before the active tool's paint().
Signals: win.tab_changed(tab|None), win.mode_changed(str), win.tool_changed(tool).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from revpdf.ui.main_window import MainWindow

MODES = ["Home", "Comment", "Edit", "Organize", "Forms", "Fill & Sign", "Protect", "Convert"]
MENUS = ["File", "Edit", "View", "Document", "Comment", "Forms", "Protect", "Tools", "Window", "Help"]


class Feature(Protocol):
    def register(self, win: "MainWindow") -> None: ...
