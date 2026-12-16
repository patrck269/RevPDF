"""View menu: zoom, layout, rotation, navigation, tools; Thumbnails/Bookmarks/Layers docks."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QActionGroup, QKeySequence
from PySide6.QtWidgets import QInputDialog

from revpdf.ui.tools.hand import HandTool
from revpdf.ui.tools.marquee_zoom import MarqueeZoomTool
from revpdf.ui.tools.select_text import SelectTextTool


def _view(win):
    tab = win.current_tab()
    return tab.view if tab is not None else None


def _with_view(win, fn):
    def run():
        v = _view(win)
        if v is not None:
            fn(v)

    return run


def register(win) -> None:
    A = win.action
    W = lambda fn: _with_view(win, fn)  # noqa: E731

    # tools
    win.make_tool_action("Home", "View/Tools", "&Hand", "hand", HandTool, "H", tip="Hand tool (H)")
    win.make_tool_action("Home", "View/Tools", "&Select Text", "text-cursor", SelectTextTool, "V",
                         tip="Select text (V)")
    win.make_tool_action("Home", "View/Tools", "&Marquee Zoom", "scan-search", MarqueeZoomTool, tip="Marquee zoom")

    # zoom
    win.add_action("Home", "View", A("Zoom &In", "zoom-in", ["Ctrl+=", "Ctrl++"], W(lambda v: v.zoom_by(1.25))),
                   separator_before=True)
    win.add_action("Home", "View", A("Zoom &Out", "zoom-out", "Ctrl+-", W(lambda v: v.zoom_by(0.8))))
    win.add_action("Home", "View", A("Fit &Page", "maximize", "Ctrl+0", W(lambda v: v.fit_page())))
    win.add_action(None, "View", A("&Actual Size", "scan", "Ctrl+1", W(lambda v: v.actual())))
    win.add_action("Home", "View", A("Fit &Width", "move-horizontal", "Ctrl+2", W(lambda v: v.fit_width())))

    # layout
    grp = QActionGroup(win)
    layout_actions = {}
    for mode, text, ic in (("single", "Single Page", "rectangle-vertical"),
                           ("continuous", "Single Page Continuous", "gallery-vertical-end"),
                           ("two_up", "Two Pages", "columns-2"),
                           ("two_up_continuous", "Two Pages Continuous", "book-open")):
        a = A(text, ic, None, W(lambda v, m=mode: v.set_layout_mode(m)), checkable=True)
        grp.addAction(a)
        layout_actions[mode] = a
        win.add_action(None, "View/Page &Layout", a)

    def sync_layout(tab):
        if tab is not None:
            layout_actions[tab.view.mode].setChecked(True)

    win.tab_changed.connect(sync_layout)

    win.add_action(None, "View/&Rotate View", A("Clockwise", "rotate-cw", "Ctrl+Shift+=", W(lambda v: v.rotate_view(90))))
    win.add_action(None, "View/&Rotate View", A("Counterclockwise", "rotate-ccw", "Ctrl+Shift+-",
                                                W(lambda v: v.rotate_view(-90))))

    def fullscreen():
        win.showNormal() if win.isFullScreen() else win.showFullScreen()

    win.add_action(None, "View", A("&Full Screen", "fullscreen", "F11", fullscreen), needs_doc=False,
                   separator_before=True)
    win.add_action(None, "View", A("&Navigation Pane", "layout-grid", "F4", win.toggle_navigation), needs_doc=False)

    # navigation
    def goto_dialog(v):
        n, ok = QInputDialog.getInt(win, "Go To Page", f"Page (1-{v.page_count()}):", v.current_page + 1, 1,
                                    v.page_count())
        if ok:
            v.goto(n - 1)

    win.add_action(None, "View/Page &Navigation", A("&Go To Page…", None, "Ctrl+Shift+N", W(goto_dialog)))
    win.add_action(None, "View/Page &Navigation", A("&First Page", "chevrons-left", "Ctrl+Home", W(lambda v: v.goto(0))))
    win.add_action("Home", "View/Page &Navigation", A("&Previous Page", "chevron-left", "Left",
                                                      W(lambda v: v.prev_page())), separator_before=True)
    win.add_action("Home", "View/Page &Navigation", A("&Next Page", "chevron-right", "Right", W(lambda v: v.next_page())))
    win.add_action(None, "View/Page &Navigation", A("&Last Page", "chevrons-right", "Ctrl+End",
                                                    W(lambda v: v.goto(v.page_count() - 1))))

    def cycle_tab(step):
        n = win.tabs.count()
        if n:
            win.tabs.setCurrentIndex((win.tabs.currentIndex() + step) % n)

    win.add_action(None, "Window", A("Next Tab", None, "Ctrl+Tab", lambda: cycle_tab(1)))
    win.add_action(None, "Window", A("Previous Tab", None, "Ctrl+Shift+Tab", lambda: cycle_tab(-1)))

    # docks
    from revpdf.ui.panels.bookmarks import BookmarksPanel
    from revpdf.ui.panels.layers import LayersPanel
    from revpdf.ui.panels.thumbnails import ThumbnailsPanel

    left = Qt.DockWidgetArea.LeftDockWidgetArea
    win.thumbnails_panel = ThumbnailsPanel(win)
    win.add_dock("Thumbnails", win.thumbnails_panel, left, "layout-grid")
    win.bookmarks_panel = BookmarksPanel(win)
    win.add_dock("Bookmarks", win.bookmarks_panel, left, "bookmark")
    win.layers_panel = LayersPanel(win)
    layers_dock = win.add_dock("Layers", win.layers_panel, left, "layers")

    def layers_empty(empty: bool):
        layers_dock.setProperty("hidden_empty", empty)
        layers_dock.toggleViewAction().setVisible(not empty)
        if empty:
            layers_dock.hide()
        elif not layers_dock.isVisible() and win.thumbnails_panel.isVisible():
            layers_dock.show()

    win.layers_panel.emptiness_changed.connect(layers_empty)
    layers_empty(True)
