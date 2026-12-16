"""Tool protocol: the active tool receives view mouse/key events first.

Event points arrive as (pno, pt_pdf) in unrotated PDF space; pno/pt are None
outside every page. Tools paint overlays in scene coordinates via PdfView helpers.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter

if TYPE_CHECKING:
    from revpdf.ui.viewer.view import PdfView


class Tool:
    name = "tool"
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, win=None):
        self.win = win
        self.view: "PdfView | None" = None

    def activate(self, view: "PdfView") -> None:
        self.view = view

    def deactivate(self) -> None:
        self.view = None

    def mouse_press(self, ev, pno, pt) -> bool:
        return False

    def mouse_move(self, ev, pno, pt) -> bool:
        return False

    def mouse_release(self, ev, pno, pt) -> bool:
        return False

    def double_click(self, ev, pno, pt) -> bool:
        return False

    def key_press(self, ev) -> bool:
        return False

    def paint(self, painter: QPainter, view: "PdfView") -> None:
        pass

    def context_menu(self, pno, pt):
        return None

    # helpers -------------------------------------------------------------------------
    def run_command(self, label: str, fn) -> bool:
        """Execute fn on the view's session; report CommandError like MainWindow.run_command."""
        if self.win is not None:
            return self.win.run_command(label, fn, session=self.view.session if self.view else None)
        self.view.session.execute(label, fn)
        return True
