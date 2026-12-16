"""Mark for Redaction tool: drag over text (quads) or Ctrl+drag a rectangle."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor

from revpdf.core.ops import redact
from revpdf.ui.tools.base import Tool
from revpdf.ui.tools.select_text import TextSelector


class RedactTool(Tool):
    name = "redact"
    cursor = Qt.CursorShape.IBeamCursor

    def __init__(self, win=None):
        super().__init__(win)
        self.sel = TextSelector()
        self._rect_mode = False
        self._a: QPointF | None = None
        self._b: QPointF | None = None
        self._pno: int | None = None

    def activate(self, view) -> None:
        super().activate(view)
        if self.win is not None:
            self.win.status("Drag over text to mark it for redaction; Ctrl+drag marks an area.", 8000)

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return ev.button() == Qt.MouseButton.LeftButton
        self._rect_mode = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if self._rect_mode:
            self._pno = pno
            self._a = self._b = self.view.mapToScene(ev.position().toPoint())
        else:
            self.sel.press(self.view, pno, pt)
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if not ev.buttons() & Qt.MouseButton.LeftButton:
            return False
        if self._rect_mode and self._a is not None:
            self._b = self.view.mapToScene(ev.position().toPoint())
        elif self.sel.pno is not None:
            if pno != self.sel.pno:
                pno, pt = self.view.nearest_page(ev.position())
            if pno == self.sel.pno:
                self.sel.move(self.view, pt)
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        view = self.view
        if self._rect_mode and self._a is not None:
            r = QRectF(self._a, view.mapToScene(ev.position().toPoint())).normalized()
            target = self._pno
            self._a = self._b = None
            if r.width() > 2 and r.height() > 2:
                rect = view.scene_to_pdf(target, pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))
                self.run_command("Mark for Redaction", lambda d: redact.mark(d, target, [rect]))
        elif self.sel.pno is not None:
            if pno != self.sel.pno:
                pno, pt = view.nearest_page(ev.position())
            self.sel.release(view, pt if pno == self.sel.pno else None)
            quads, target = self.sel.quads(view), self.sel.pno
            self.sel.clear()
            if quads:
                self.run_command("Mark for Redaction", lambda d: redact.mark(d, target, quads))
        view.viewport().update()
        return True

    def key_press(self, ev) -> bool:
        if ev.key() == Qt.Key.Key_Escape and self.win is not None:
            self.win.set_tool(None)
            return True
        return False

    def paint(self, painter, view) -> None:
        self.sel.paint(painter, view, QColor(220, 0, 0, 70))
        if self._a is not None and self._b is not None:
            painter.setPen(view.outline_pen(QColor(220, 0, 0), 1.5))
            painter.setBrush(QColor(220, 0, 0, 40))
            painter.drawRect(QRectF(self._a, self._b).normalized())
