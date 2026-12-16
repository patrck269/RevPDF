"""Crop tool: drag a rectangle on a page, adjust with handles, Enter applies."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath

from revpdf.core.ops import pages
from revpdf.ui.tools.base import Tool
from revpdf.ui.viewer.view import qrect

HANDLE_PX = 7


class CropTool(Tool):
    name = "crop"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None):
        super().__init__(win)
        self.pno: int | None = None
        self.rect: QRectF | None = None  # scene coords
        self._drag: str | None = None  # "new" | "move" | handle id
        self._origin = QPointF()
        self._start_rect = QRectF()

    def activate(self, view) -> None:
        super().activate(view)
        self.pno, self.rect, self._drag = None, None, None
        if self.win is not None:
            self.win.status("Drag a rectangle to crop, then press Enter (Esc cancels).", 8000)

    # ---------------------------------------------------------------- geometry
    def _page_scene_rect(self, pno: int) -> QRectF:
        it = self.view.items_[pno]
        return it.mapRectToScene(it.page_rect())

    def _handles(self) -> dict[str, QRectF]:
        r = self.rect
        s = HANDLE_PX / self.view.zoom
        pts = {"tl": r.topLeft(), "tr": r.topRight(), "bl": r.bottomLeft(), "br": r.bottomRight(),
               "t": QPointF(r.center().x(), r.top()), "b": QPointF(r.center().x(), r.bottom()),
               "l": QPointF(r.left(), r.center().y()), "r": QPointF(r.right(), r.center().y())}
        return {k: QRectF(p.x() - s, p.y() - s, 2 * s, 2 * s) for k, p in pts.items()}

    def _hit(self, sp: QPointF) -> str | None:
        if self.rect is None:
            return None
        for k, h in self._handles().items():
            if h.contains(sp):
                return k
        return "move" if self.rect.contains(sp) else None

    def crop_rect_pdf(self) -> pymupdf.Rect | None:
        if self.rect is None or self.pno is None:
            return None
        r = self.rect
        return self.view.scene_to_pdf(self.pno, pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))

    # ---------------------------------------------------------------- events
    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        sp = self.view.mapToScene(ev.position().toPoint())
        hit = self._hit(sp)
        if hit is not None:
            self._drag = hit
        elif pno is not None:
            self.pno = pno
            self._drag = "new"
            self.rect = QRectF(sp, sp)
        else:
            return True
        self._origin = sp
        self._start_rect = QRectF(self.rect)
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        sp = self.view.mapToScene(ev.position().toPoint())
        if self._drag is None:
            hit = self._hit(sp)
            cur = {"move": Qt.CursorShape.SizeAllCursor, "tl": Qt.CursorShape.SizeFDiagCursor,
                   "br": Qt.CursorShape.SizeFDiagCursor, "tr": Qt.CursorShape.SizeBDiagCursor,
                   "bl": Qt.CursorShape.SizeBDiagCursor, "t": Qt.CursorShape.SizeVerCursor,
                   "b": Qt.CursorShape.SizeVerCursor, "l": Qt.CursorShape.SizeHorCursor,
                   "r": Qt.CursorShape.SizeHorCursor}.get(hit or "", self.cursor)
            self.view.viewport().setCursor(cur)
            return False
        bounds = self._page_scene_rect(self.pno)
        sp = QPointF(min(max(sp.x(), bounds.left()), bounds.right()), min(max(sp.y(), bounds.top()), bounds.bottom()))
        r = QRectF(self._start_rect)
        if self._drag == "new":
            r = QRectF(self._origin, sp).normalized()
        elif self._drag == "move":
            d = sp - self._origin
            r.translate(d)
            if r.left() < bounds.left():
                r.moveLeft(bounds.left())
            if r.top() < bounds.top():
                r.moveTop(bounds.top())
            if r.right() > bounds.right():
                r.moveRight(bounds.right())
            if r.bottom() > bounds.bottom():
                r.moveBottom(bounds.bottom())
        else:
            if "l" in self._drag:
                r.setLeft(sp.x())
            if "r" in self._drag:
                r.setRight(sp.x())
            if "t" in self._drag:
                r.setTop(sp.y())
            if "b" in self._drag:
                r.setBottom(sp.y())
            r = r.normalized()
        self.rect = r
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._drag is None:
            return False
        self._drag = None
        if self.rect is not None and (self.rect.width() < 2 or self.rect.height() < 2):
            self.rect = None
        self.view.viewport().update()
        return True

    def double_click(self, ev, pno, pt) -> bool:
        if self.rect is not None and self.rect.contains(self.view.mapToScene(ev.position().toPoint())):
            self.apply()
            return True
        return False

    def key_press(self, ev) -> bool:
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.apply()
            return True
        if ev.key() == Qt.Key.Key_Escape:
            if self.rect is not None:
                self.rect = None
                self.view.viewport().update()
            elif self.win is not None:
                self.win.set_tool(None)
            return True
        return False

    def apply(self) -> bool:
        r = self.crop_rect_pdf()
        if r is None:
            return False
        pno = self.pno
        ok = self.run_command("Crop Page", lambda d: pages.crop(d, [pno], r))
        self.rect = None
        if self.view is not None:
            self.view.viewport().update()
        return ok

    def paint(self, painter, view) -> None:
        if self.rect is None or self.pno is None or self.pno >= view.page_count():
            return
        page = self._page_scene_rect(self.pno)
        path = QPainterPath()
        path.addRect(page)
        inner = QPainterPath()
        inner.addRect(self.rect)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawPath(path.subtracted(inner))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(view.outline_pen(QColor(0, 120, 215), 1.5))
        painter.drawRect(self.rect)
        if self._drag != "new":
            painter.setBrush(QColor("white"))
            painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
            for h in self._handles().values():
                painter.drawRect(h)
