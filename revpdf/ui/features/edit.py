"""Edit mode: edit text & images in place, add text/images, links, bookmarks, attachments, decorations."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt

from revpdf.ui.tools.edit_content import EditContentTool, ask_image_file
from revpdf.ui.tools.link_tool import LinkTool

PERM = pymupdf.PDF_PERM_MODIFY


def register(win) -> None:
    from revpdf.ui.dialogs.background import BackgroundDialog
    from revpdf.ui.dialogs.bates import BatesDialog
    from revpdf.ui.dialogs.header_footer import HeaderFooterDialog
    from revpdf.ui.dialogs.page_decor import run_dialog
    from revpdf.ui.dialogs.watermark import WatermarkDialog
    from revpdf.ui.panels.attachments import AttachmentsPanel

    A = win.action
    menu = "Tools/Edit PDF"

    def tool() -> EditContentTool | None:
        t = win.current_tool()
        return t if isinstance(t, EditContentTool) else None

    def with_tool(fn):
        def run():
            t = tool()
            if t is not None:
                fn(t)
        return run

    win.make_tool_action("Edit", menu, "Edit Text && Images", "file-pen-line", EditContentTool, perm=PERM,
                         tip="Click text to edit it; drag text or images to move them")
    win.make_tool_action("Edit", menu, "Add Text", "type", lambda w: EditContentTool(w, add="text"), perm=PERM,
                         tip="Drag a box or click to add new text")

    def add_image():
        path = ask_image_file(win)
        if path:
            win.set_tool(EditContentTool(win, add="image", image_path=path))
            win.status("Drag to place the image, or click to place it at its natural size", 8000)

    win.add_action("Edit", menu, A("Add Image…", "image-plus", None, add_image), perm=PERM)
    win.make_tool_action("Edit", menu, "Link", "link", LinkTool, perm=PERM,
                         tip="Drag to create a link; double-click a link to edit it")

    has_image = lambda tab: tab is not None and tool() is not None and tool().selected_image() is not None  # noqa: E731
    has_sel = lambda tab: tab is not None and tool() is not None and tool().sel is not None  # noqa: E731
    win.add_action("Edit", menu, A("Replace Image…", "replace", None, with_tool(lambda t: t.replace_selected_image())),
                   perm=PERM, separator_before=True, enabled_when=has_image)
    win.add_action("Edit", menu, A("Rotate Image Clockwise", "rotate-cw", None,
                                   with_tool(lambda t: t.rotate_selected_image(-90))), perm=PERM, enabled_when=has_image)
    win.add_action("Edit", menu, A("Rotate Image Counterclockwise", "rotate-ccw", None,
                                   with_tool(lambda t: t.rotate_selected_image(90))), perm=PERM, enabled_when=has_image)
    win.add_action("Edit", menu, A("Save Image As…", "image-down", None, with_tool(lambda t: t.save_selected_image())),
                   enabled_when=has_image)
    win.add_action("Edit", menu, A("Delete Selected", "trash-2", None, with_tool(lambda t: t.delete_selected())),
                   perm=PERM, enabled_when=has_sel)

    docmenu = "Document"
    win.add_action("Edit", docmenu, A("Header && Footer…", "panel-top", None,
                                      lambda: run_dialog(win, HeaderFooterDialog, "Header & Footer")),
                   perm=PERM, separator_before=True)
    win.add_action("Edit", docmenu, A("Watermark…", "droplet", None, lambda: run_dialog(win, WatermarkDialog, "Watermark")),
                   perm=PERM)
    win.add_action("Edit", docmenu, A("Background…", "paint-bucket", None,
                                      lambda: run_dialog(win, BackgroundDialog, "Background")), perm=PERM)
    win.add_action("Edit", docmenu, A("Bates Numbering…", "hash", None,
                                      lambda: run_dialog(win, BatesDialog, "Bates Numbering")), perm=PERM)

    win.add_action("Edit", docmenu, A("Add Bookmark", "bookmark-plus", "Ctrl+B",
                                      lambda: (win.bookmarks_panel.parentWidget().show(),
                                               win.bookmarks_panel.parentWidget().raise_(),
                                               win.bookmarks_panel.new_bookmark()),
                                      tip="Add a bookmark for the current view (Ctrl+B)"),
                   perm=PERM, separator_before=True)

    win.attachments_panel = AttachmentsPanel(win)
    dock = win.add_dock("Attachments", win.attachments_panel, Qt.DockWidgetArea.LeftDockWidgetArea, "paperclip")

    def attach():
        dock.show()
        dock.raise_()
        win.attachments_panel.add_dialog()

    win.add_action("Edit", docmenu, A("Attach File…", "paperclip", None, attach), perm=PERM)
