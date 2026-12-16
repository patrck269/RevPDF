"""Digitally Sign tool: drag the signature rectangle or click an empty signature field."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor

from revpdf.ui.tools.base import Tool


def empty_signature_field_at(doc, pno: int, pt) -> str | None:
    page = doc[pno]
    for w in page.widgets(types=[pymupdf.PDF_WIDGET_TYPE_SIGNATURE]):
        if pymupdf.Point(pt) in w.rect:
            v = doc.xref_get_key(w.xref, "V")
            if v[0] == "null":
                return w.field_name
    return None


class CertSignTool(Tool):
    name = "cert_sign"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None, on_request=None):
        super().__init__(win)
        self.on_request = on_request  # callable(pno, rect_pdf | None, field_name | None)
        self._a: QPointF | None = None
        self._b: QPointF | None = None
        self._pno: int | None = None

    def activate(self, view) -> None:
        super().activate(view)
        if self.win is not None:
            self.win.status("Drag a rectangle for the signature, or click an empty signature field.", 8000)

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if pno is None:
            return True
        field = empty_signature_field_at(self.view.doc, pno, pt)
        if field:
            self._request(pno, None, field)
            return True
        self._pno = pno
        self._a = self._b = self.view.mapToScene(ev.position().toPoint())
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self._a is None:
            return False
        self._b = self.view.mapToScene(ev.position().toPoint())
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._a is None:
            return False
        r = QRectF(self._a, self.view.mapToScene(ev.position().toPoint())).normalized()
        target = self._pno
        self._a = self._b = None
        self.view.viewport().update()
        if r.width() < 10 or r.height() < 10:
            r = QRectF(r.left(), r.top(), 180, 50)
        rect = self.view.scene_to_pdf(target, pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))
        self._request(target, rect, None)
        return True

    def _request(self, pno, rect, field) -> None:
        if self.on_request is not None:
            self.on_request(pno, rect, field)

    def key_press(self, ev) -> bool:
        if ev.key() == Qt.Key.Key_Escape and self.win is not None:
            self.win.set_tool(None)
            return True
        return False

    def paint(self, painter, view) -> None:
        if self._a is not None and self._b is not None:
            painter.setPen(view.outline_pen(QColor(0, 90, 200), 1.5))
            painter.setBrush(QColor(0, 90, 200, 30))
            painter.drawRect(QRectF(self._a, self._b).normalized())
