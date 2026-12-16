"""Marquee zoom: drag a rectangle, zoom to fit it."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor

from revpdf.ui.tools.base import Tool


class MarqueeZoomTool(Tool):
    name = "marquee_zoom"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None):
        super().__init__(win)
        self._a: QPointF | None = None
        self._b: QPointF | None = None

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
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
        self._a = self._b = None
        view = self.view
        if r.width() < 4 or r.height() < 4:
            view.set_zoom(view.zoom * 2, anchor=ev.position().toPoint())
        else:
            vp = view.viewport().rect()
            z = min(vp.width() / r.width(), vp.height() / r.height())
            view.set_zoom(z)
            view.centerOn(r.center())
        view.viewport().update()
        return True

    def paint(self, painter, view) -> None:
        if self._a is None or self._b is None:
            return
        painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
        painter.setBrush(QColor(0, 120, 215, 40))
        painter.drawRect(QRectF(self._a, self._b).normalized())
