"""File and Edit menus: open/save/print/properties/preferences, undo/redo/copy/find."""
from __future__ import annotations

import os

from PySide6.QtGui import QAction, QKeySequence

from revpdf.settings import settings


def register(win) -> None:
    A = win.action

    # ---------------------------------------------------------------- File
    win.add_action("Home", "File", A("&Open…", "folder-open", QKeySequence.StandardKey.Open, win.open_dialog,
                                     tip="Open a PDF or image (Ctrl+O)"), needs_doc=False)
    recent = win.menu("File/Open &Recent")

    def rebuild_recent():
        recent.clear()
        files = settings.recent_files
        for i, p in enumerate(files):
            a = QAction(f"&{i + 1 if i < 9 else 0} {os.path.basename(p)}", recent)
            a.setToolTip(p)
            a.triggered.connect(lambda _c=False, path=p: win.open_path(path))
            recent.addAction(a)
        if files:
            recent.addSeparator()
            clr = QAction("Clear Recent Files", recent)
            clr.triggered.connect(lambda: (settings.clear_recent(), rebuild_recent(), win.home.reload()))
            recent.addAction(clr)
        recent.setEnabled(bool(files))

    win.rebuild_recent_menu = rebuild_recent
    rebuild_recent()

    def save():
        tab = win.current_tab()
        if tab is not None:
            win.save_tab(tab)

    def save_as():
        tab = win.current_tab()
        if tab is not None:
            win.save_tab(tab, save_as=True)

    win.add_action("Home", "File", A("&Save", "save", QKeySequence.StandardKey.Save, save, tip="Save (Ctrl+S)"),
                   separator_before=True)
    win.add_action(None, "File", A("Save &As…", "save-all", "Ctrl+Shift+S", save_as))
    win.add_action(None, "File", A("&Close", "x", "Ctrl+W", lambda: win.close_tab(win.current_tab())))

    def do_print():
        from revpdf.ui.dialogs.print import PrintDialog

        tab = win.current_tab()
        if tab is not None:
            PrintDialog(win, tab).exec()

    def do_preview():
        from revpdf.ui.dialogs.print import print_preview

        tab = win.current_tab()
        if tab is not None:
            print_preview(win, tab)

    import pymupdf

    win.add_action("Home", "File", A("&Print…", "printer", QKeySequence.StandardKey.Print, do_print,
                                     tip="Print (Ctrl+P)"), separator_before=True, perm=pymupdf.PDF_PERM_PRINT)
    win.add_action(None, "File", A("Print Pre&view…", None, None, do_preview), perm=pymupdf.PDF_PERM_PRINT)

    def props():
        from revpdf.ui.dialogs.properties import PropertiesDialog

        tab = win.current_tab()
        if tab is not None:
            PropertiesDialog(win, tab).exec()

    def prefs():
        from revpdf.ui.dialogs.preferences import PreferencesDialog

        PreferencesDialog(win).exec()

    win.add_action(None, "File", A("P&roperties…", "info", "Ctrl+D", props), separator_before=True)
    win.add_action(None, "File", A("Pre&ferences…", "settings", "Ctrl+K", prefs), needs_doc=False)
    win.add_action(None, "File", A("E&xit", "log-out", "Ctrl+Q", win.close), needs_doc=False, separator_before=True)

    # ---------------------------------------------------------------- Edit
    undo = A("&Undo", "undo-2", QKeySequence.StandardKey.Undo, lambda: _tab_call(win, "undo"))
    redo = A("&Redo", "redo-2", ["Ctrl+Y", "Ctrl+Shift+Z"], lambda: _tab_call(win, "redo"))

    def undo_ok(tab):
        s = tab.session
        undo.setText(f"&Undo {s.undo_label}" if s.can_undo else "&Undo")
        return s.can_undo

    def redo_ok(tab):
        s = tab.session
        redo.setText(f"&Redo {s.redo_label}" if s.can_redo else "&Redo")
        return s.can_redo

    win.add_action("Home", "Edit", undo, enabled_when=undo_ok, separator_before=True)
    win.add_action("Home", "Edit", redo, enabled_when=redo_ok)

    def copy():
        tool = win.current_tool()
        if hasattr(tool, "copy"):
            tool.copy()

    def select_all():
        from revpdf.ui.tools.select_text import SelectTextTool

        tool = win.current_tool()
        if not isinstance(tool, SelectTextTool):
            tool = SelectTextTool(win)
            win.set_tool(tool)
        tool.select_all()

    win.add_action(None, "Edit", A("&Copy", "copy", QKeySequence.StandardKey.Copy, copy), separator_before=True)
    win.add_action(None, "Edit", A("Select &All", None, QKeySequence.StandardKey.SelectAll, select_all))

    def find():
        tab = win.current_tab()
        if tab is None:
            return
        tool = win.current_tool()
        text = ""
        if hasattr(tool, "sel") and getattr(tool.sel, "active", False):
            text = tool.sel.text(tab.view).splitlines()[0] if tool.sel.text(tab.view) else ""
        tab.find_bar.open_bar(text or None)

    def find_next(back=False):
        tab = win.current_tab()
        if tab is None:
            return
        if not tab.find_bar.isVisible():
            tab.find_bar.open_bar()
            return
        tab.find_bar.prev() if back else tab.find_bar.next()

    win.add_action("Home", "Edit", A("&Find…", "search", QKeySequence.StandardKey.Find, find, tip="Find (Ctrl+F)"),
                   separator_before=True)
    win.add_action(None, "Edit", A("Find &Next", None, "F3", find_next))
    win.add_action(None, "Edit", A("Find &Previous", None, "Shift+F3", lambda: find_next(True)))

    # ---------------------------------------------------------------- Help
    def about():
        import pymupdf
        from PySide6 import __version__ as pyside_version
        from PySide6.QtWidgets import QMessageBox

        from revpdf import __version__

        QMessageBox.about(
            win, "About RevPDF",
            f"<b>RevPDF {__version__}</b><br>A PDF editor for Windows.<br><br>"
            f"PyMuPDF {pymupdf.VersionBind} (MuPDF {pymupdf.VersionFitz}), Qt for Python {pyside_version}.<br>"
            "Licensed under the GNU AGPL v3 or later. Bundles Ghostscript and Tesseract language data; "
            "icons from Lucide (ISC).")

    win.add_action(None, "Help", A("&About RevPDF", "help-circle", None, about), needs_doc=False)


def _tab_call(win, name: str) -> None:
    tab = win.current_tab()
    if tab is None:
        return
    from revpdf.core.session import CommandError

    try:
        getattr(tab.session, name)()
    except (CommandError, OSError) as e:
        win.warn(str(e))
