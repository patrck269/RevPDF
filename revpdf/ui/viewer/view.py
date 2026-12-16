"""PDF page viewer: QGraphicsView whose scene units are display points (72/in)."""
from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING, Callable

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QFrame, QGraphicsProxyWidget, QGraphicsScene, QGraphicsView

from revpdf.core import geometry
from revpdf.core.render import TileCache, pixmap_to_qimage, render_tile
from revpdf.core.session import ChangeSet, DocumentSession
from revpdf.ui.viewer import layout
from revpdf.ui.viewer.page_item import PageItem

if TYPE_CHECKING:
    from revpdf.ui.tools.base import Tool

GAP = 12.0
PREVIEW_SCALE = 0.25


class PageGeom:
    """Display size and rotation matrices of a page (duck-types a Page for core.geometry)."""

    __slots__ = ("w", "h", "rotation", "rotation_matrix", "derotation_matrix")

    def __init__(self, page: pymupdf.Page):
        r = page.rect
        self.w, self.h = r.width, r.height
        self.rotation = page.rotation
        self.rotation_matrix = page.rotation_matrix
        self.derotation_matrix = page.derotation_matrix


def qrect(r: pymupdf.Rect) -> QRectF:
    return QRectF(r.x0, r.y0, r.width, r.height)


def qpoint(p: pymupdf.Point) -> QPointF:
    return QPointF(p.x, p.y)


def qpoly(q: pymupdf.Quad) -> QPolygonF:
    return QPolygonF([QPointF(q.ul.x, q.ul.y), QPointF(q.ur.x, q.ur.y), QPointF(q.lr.x, q.lr.y), QPointF(q.ll.x, q.ll.y)])


class PdfView(QGraphicsView):
    zoom_changed = Signal(float)
    page_changed = Signal(int)
    layout_changed = Signal()

    def __init__(self, session: DocumentSession, parent=None):
        super().__init__(parent)
        self.session = session
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor(0x52, 0x56, 0x59))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.zoom = 1.0
        self.fit_mode: str | None = None
        self.mode = "continuous"
        self.view_rotation = 0
        self.items_: list[PageItem] = []
        self.geoms: list[PageGeom] = []
        self.tiles = TileCache()
        self._queue: OrderedDict[tuple, tuple] = OrderedDict()
        self._previews: dict[int, tuple[int, object]] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._process_queue)
        self._current = 0
        self._spread = 0
        self.tool: Tool | None = None
        self.overlay_painters: list[Callable[[QPainter, "PdfView"], None]] = []
        self.search_hits: dict[int, list[pymupdf.Quad]] = {}
        self.current_hit: tuple[int, int] | None = None
        self.verticalScrollBar().valueChanged.connect(self._update_current)
        self.horizontalScrollBar().valueChanged.connect(self._update_current)
        session.changed.connect(self._on_changed)
        self.rebuild()

    # ------------------------------------------------------------------ geometry
    @property
    def doc(self) -> pymupdf.Document:
        return self.session.doc

    def page_count(self) -> int:
        return len(self.geoms)

    def page_geom(self, pno: int) -> PageGeom:
        return self.geoms[pno]

    def page_revision(self, pno: int) -> int:
        revs = self.session.page_rev
        return revs[pno] if pno < len(revs) else 0

    def rebuild(self) -> None:
        keep = self._current
        doc = self.doc
        self.geoms = [PageGeom(doc[i]) for i in range(doc.page_count)]
        scene = self.scene()
        while len(self.items_) > len(self.geoms):
            scene.removeItem(self.items_.pop())
        for i, g in enumerate(self.geoms):
            if i < len(self.items_):
                self.items_[i].set_size(g.w, g.h)
            else:
                it = PageItem(self, i, g.w, g.h)
                scene.addItem(it)
                self.items_.append(it)
        self._queue.clear()
        self._previews.clear()
        self._current = min(keep, max(len(self.geoms) - 1, 0))
        self.relayout()
        self.goto(self._current)

    def relayout(self) -> None:
        sizes = [(g.w, g.h) for g in self.geoms]
        pos, tw, th = layout.positions(sizes, self.mode, GAP)
        for it, (x, y) in zip(self.items_, pos):
            it.setPos(x, y)
        if self.mode in ("single", "two_up") and self.items_:
            groups = layout.spreads(len(self.items_), self.mode)
            self._spread = min(self._spread, len(groups) - 1)
            shown = set(groups[self._spread])
            bounds = QRectF()
            for it in self.items_:
                vis = it.pno in shown
                it.setVisible(vis)
                if vis:
                    bounds = bounds.united(it.sceneBoundingRect())
            self.scene().setSceneRect(bounds.adjusted(-GAP, -GAP, GAP, GAP))
        else:
            for it in self.items_:
                it.setVisible(True)
            self.scene().setSceneRect(0, 0, tw, th)
        if self.fit_mode:
            self._apply_fit()
        self.layout_changed.emit()
        self.viewport().update()

    def _on_changed(self, cs: ChangeSet) -> None:
        if cs.pages is None or len(self.geoms) != self.doc.page_count:
            self.rebuild()
            return
        doc = self.doc
        resized = False
        for p in cs.pages:
            if 0 <= p < len(self.geoms):
                g = PageGeom(doc[p])
                old = self.geoms[p]
                self.geoms[p] = g
                if (g.w, g.h) != (old.w, old.h):
                    self.items_[p].set_size(g.w, g.h)
                    resized = True
                self._previews.pop(p, None)
                self.items_[p].update()
        if resized:
            self.relayout()
        self.viewport().update()

    # ------------------------------------------------------------------ coordinates
    def pdf_to_scene(self, pno: int, obj):
        d = geometry.to_display(self.geoms[pno], obj)
        pos = self.items_[pno].pos()
        return _offset(d, pos.x(), pos.y())

    def scene_to_pdf(self, pno: int, obj):
        pos = self.items_[pno].pos()
        return geometry.to_pdf(self.geoms[pno], _offset(obj, -pos.x(), -pos.y()))

    def page_at(self, view_pos) -> tuple[int, pymupdf.Point] | None:
        sp = self.mapToScene(view_pos.toPoint() if hasattr(view_pos, "toPoint") else view_pos)
        for it in self.scene().items(sp):
            if isinstance(it, PageItem) and it.isVisible() and it.page_rect().contains(it.mapFromScene(sp)):
                return it.pno, self.scene_to_pdf(it.pno, pymupdf.Point(sp.x(), sp.y()))
        return None

    def nearest_page(self, view_pos) -> tuple[int, pymupdf.Point]:
        """Like page_at but clamps to the closest page (for drags leaving the page)."""
        hit = self.page_at(view_pos)
        if hit:
            return hit
        sp = self.mapToScene(view_pos.toPoint() if hasattr(view_pos, "toPoint") else view_pos)
        best, bd = 0, None
        for it in self.items_:
            if not it.isVisible():
                continue
            r = it.sceneBoundingRect()
            dx = max(r.left() - sp.x(), 0, sp.x() - r.right())
            dy = max(r.top() - sp.y(), 0, sp.y() - r.bottom())
            d = dx * dx + dy * dy
            if bd is None or d < bd:
                best, bd = it.pno, d
        return best, self.scene_to_pdf(best, pymupdf.Point(sp.x(), sp.y()))

    def pdf_rect_to_view(self, pno: int, r: pymupdf.Rect) -> QRectF:
        sr = qrect(self.pdf_to_scene(pno, r))
        return self.mapFromScene(sr).boundingRect().toRectF()

    # ------------------------------------------------------------------ rendering
    def device_scale(self) -> float:
        return self.zoom * self.devicePixelRatioF()

    def preview_image(self, pno: int, rev: int):
        hit = self._previews.get(pno)
        if hit and hit[0] == rev:
            return hit[1]
        key = ("preview", pno, rev)
        if key not in self._queue:
            self._queue[key] = (pno, rev)
            self._queue.move_to_end(key, last=False)
            self._timer.start()
        return hit[1] if hit else None

    def request_tile(self, pno: int, rev: int, scale: float, tx: int, ty: int, target: QRectF) -> None:
        key = TileCache.key(pno, rev, scale, tx, ty)
        if key not in self._queue:
            self._queue[key] = (pno, rev, scale, tx, ty, QRectF(target))
            self._timer.start()

    def _process_queue(self) -> None:
        if self.session.doc is None:
            self._queue.clear()
            self._timer.stop()
            return
        while self._queue:
            key, job = self._queue.popitem(last=False)
            pno = job[0]
            if pno >= len(self.items_) or job[1] != self.page_revision(pno):
                continue
            if key[0] == "preview":
                pix = self.doc[pno].get_pixmap(matrix=pymupdf.Matrix(PREVIEW_SCALE, PREVIEW_SCALE), alpha=False)
                self._previews[pno] = (job[1], pixmap_to_qimage(pix))
                self.items_[pno].update()
                return
            _, rev, scale, tx, ty, target = job
            if abs(scale - self.device_scale()) > 1e-6:
                continue
            clip = pymupdf.Rect(target.left(), target.top(), target.right(), target.bottom())
            self.tiles.put(key, render_tile(self.doc, pno, scale, clip))
            self.items_[pno].update(target)
            return
        self._timer.stop()

    def drain_render_queue(self) -> None:
        """Render every queued tile now (tests and screenshots)."""
        while self._queue:
            self._process_queue()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if self.search_hits:
            painter.setPen(Qt.PenStyle.NoPen)
            for pno, quads in self.search_hits.items():
                if pno >= len(self.items_) or not self.items_[pno].isVisible():
                    continue
                for i, q in enumerate(quads):
                    cur = self.current_hit == (pno, i)
                    painter.setBrush(QColor(255, 140, 0, 120) if cur else QColor(255, 230, 0, 100))
                    painter.drawPolygon(qpoly(self.pdf_to_scene(pno, q)))
        for fn in list(self.overlay_painters):
            painter.save()
            fn(painter, self)
            painter.restore()
        if self.tool is not None:
            painter.save()
            self.tool.paint(painter, self)
            painter.restore()

    # ------------------------------------------------------------------ zoom/rotation
    def _apply_transform(self) -> None:
        t = QTransform()
        t.scale(self.zoom, self.zoom)
        t.rotate(self.view_rotation)
        self.setTransform(t)

    def set_zoom(self, z: float, anchor=None, keep_fit: bool = False) -> None:
        z = max(0.1, min(64.0, z))
        if not keep_fit:
            self.fit_mode = None
        vp = self.viewport().rect()
        anchor = anchor if anchor is not None else vp.center()
        scene_pt = self.mapToScene(anchor)
        self.zoom = z
        self._apply_transform()
        self._queue.clear()
        new_vp_pt = self.mapFromScene(scene_pt)
        delta = new_vp_pt - anchor
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + delta.y())
        self.zoom_changed.emit(self.zoom)
        self.viewport().update()

    def _spread_size(self) -> tuple[float, float]:
        if not self.geoms:
            return (612, 792)
        group = layout.spreads(len(self.geoms), self.mode)[layout.spread_of(self._current, self.mode)]
        w = sum(self.geoms[p].w for p in group) + GAP * (len(group) - 1)
        h = max(self.geoms[p].h for p in group)
        if self.view_rotation % 180:
            w, h = h, w
        return w + 2 * GAP, h + 2 * GAP

    def _apply_fit(self) -> None:
        vp = self.viewport().rect()
        w, h = self._spread_size()
        if self.fit_mode == "fit_width":
            z = vp.width() / w
        else:
            z = min(vp.width() / w, vp.height() / h)
        if abs(z - self.zoom) > 1e-4:
            self.set_zoom(z, keep_fit=True)

    def fit_width(self) -> None:
        self.fit_mode = "fit_width"
        self._apply_fit()
        self.goto(self._current)

    def fit_page(self) -> None:
        self.fit_mode = "fit_page"
        self._apply_fit()
        self.goto(self._current)

    def actual(self) -> None:
        self.set_zoom(self.logicalDpiX() / 72.0)

    def zoom_by(self, factor: float) -> None:
        self.set_zoom(self.zoom * factor)

    def rotate_view(self, delta: int) -> None:
        self.view_rotation = (self.view_rotation + delta) % 360
        self._apply_transform()
        if self.fit_mode:
            self._apply_fit()
        self.goto(self._current)

    def set_layout_mode(self, mode: str) -> None:
        if mode not in layout.MODES:
            raise ValueError(mode)
        cur = self._current
        self.mode = mode
        self._spread = layout.spread_of(cur, mode)
        self.relayout()
        self.goto(cur)

    # ------------------------------------------------------------------ navigation
    @property
    def current_page(self) -> int:
        return self._current

    def _visible_scene_rect(self) -> QRectF:
        return self.mapToScene(self.viewport().rect()).boundingRect()

    def _update_current(self) -> None:
        if not self.items_:
            return
        vis = self._visible_scene_rect()
        best, area = self._current, -1.0
        for it in self.items_:
            if not it.isVisible():
                continue
            inter = it.sceneBoundingRect().intersected(vis)
            a = inter.width() * inter.height()
            if a > area:
                best, area = it.pno, a
        if best != self._current:
            self._current = best
            self.page_changed.emit(best)

    def goto(self, pno: int, point_pdf: pymupdf.Point | None = None) -> None:
        if not self.items_:
            return
        pno = max(0, min(pno, len(self.items_) - 1))
        if self.mode in ("single", "two_up"):
            sp = layout.spread_of(pno, self.mode)
            if sp != self._spread:
                self._spread = sp
                self.relayout()
        if point_pdf is not None:
            target = self.pdf_to_scene(pno, pymupdf.Point(point_pdf))
            tx, ty = target.x, target.y
        else:
            r = self.items_[pno].sceneBoundingRect()
            tx, ty = r.center().x(), r.top()
        vis = self._visible_scene_rect()
        if self.view_rotation == 0:
            self.centerOn(QPointF(tx if point_pdf is not None else vis.center().x(), ty - GAP / 2 + vis.height() / 2))
        else:
            self.centerOn(QPointF(tx, ty))
        if pno != self._current:
            self._current = pno
            self.page_changed.emit(pno)
        else:
            self._update_current()
            if self._current != pno:
                self._current = pno
                self.page_changed.emit(pno)

    def next_page(self) -> None:
        step = 2 if self.mode in ("two_up", "two_up_continuous") else 1
        self.goto(min(self._current + step, len(self.items_) - 1))

    def prev_page(self) -> None:
        step = 2 if self.mode in ("two_up", "two_up_continuous") else 1
        self.goto(max(self._current - step, 0))

    # ------------------------------------------------------------------ tools & events
    def shutdown(self) -> None:
        """Stop background rendering before the session closes."""
        self._timer.stop()
        self._queue.clear()
        self.set_tool(None)
        try:
            self.session.changed.disconnect(self._on_changed)
        except (RuntimeError, TypeError):
            pass

    def set_tool(self, tool: "Tool | None") -> None:
        if self.tool is not None:
            self.tool.deactivate()
        self.tool = tool
        if tool is not None:
            tool.activate(self)
            self.viewport().setCursor(tool.cursor)
        else:
            self.viewport().unsetCursor()
        self.viewport().update()

    def _proxy_at(self, pos) -> bool:
        it = self.itemAt(pos)
        while it is not None:
            if isinstance(it, QGraphicsProxyWidget):
                return True
            it = it.parentItem()
        return False

    def _hit(self, ev):
        hit = self.page_at(ev.position())
        return (hit[0], hit[1]) if hit else (None, None)

    def mousePressEvent(self, ev):
        if self._proxy_at(ev.position().toPoint()):
            return super().mousePressEvent(ev)
        if self.tool is not None:
            pno, pt = self._hit(ev)
            if self.tool.mouse_press(ev, pno, pt):
                ev.accept()
                return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self.tool is not None and not (ev.buttons() == Qt.MouseButton.NoButton and self._proxy_at(ev.position().toPoint())):
            pno, pt = self._hit(ev)
            if self.tool.mouse_move(ev, pno, pt):
                ev.accept()
                return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self.tool is not None:
            pno, pt = self._hit(ev)
            if self.tool.mouse_release(ev, pno, pt):
                ev.accept()
                return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if self._proxy_at(ev.position().toPoint()):
            return super().mouseDoubleClickEvent(ev)
        if self.tool is not None:
            pno, pt = self._hit(ev)
            if self.tool.double_click(ev, pno, pt):
                ev.accept()
                return
        super().mouseDoubleClickEvent(ev)

    def keyPressEvent(self, ev):
        if self.scene().focusItem() is not None:
            return super().keyPressEvent(ev)
        if self.tool is not None and self.tool.key_press(ev):
            ev.accept()
            return
        k = ev.key()
        if self.mode in ("single", "two_up") and k in (Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.next_page()
        elif self.mode in ("single", "two_up") and k == Qt.Key.Key_PageUp:
            self.prev_page()
        elif k == Qt.Key.Key_Home and not ev.modifiers():
            self.goto(0)
        elif k == Qt.Key.Key_End and not ev.modifiers():
            self.goto(len(self.items_) - 1)
        else:
            super().keyPressEvent(ev)

    def contextMenuEvent(self, ev):
        if self._proxy_at(ev.pos()):
            return super().contextMenuEvent(ev)
        if self.tool is not None:
            hit = self.page_at(QPointF(ev.pos()))
            menu = self.tool.context_menu(hit[0], hit[1]) if hit else self.tool.context_menu(None, None)
            if menu is not None:
                menu.exec(ev.globalPos())
                return
        super().contextMenuEvent(ev)

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = ev.angleDelta().y() / 120.0
            if steps:
                self.set_zoom(self.zoom * (1.2 ** steps), anchor=ev.position().toPoint())
            ev.accept()
            return
        if self.mode in ("single", "two_up"):
            vsb = self.verticalScrollBar()
            dy = ev.angleDelta().y()
            if dy < 0 and vsb.value() >= vsb.maximum():
                self.next_page()
                ev.accept()
                return
            if dy > 0 and vsb.value() <= vsb.minimum():
                self.prev_page()
                ev.accept()
                return
        super().wheelEvent(ev)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.fit_mode:
            self._apply_fit()

    def scene_brush(self, color: QColor) -> QBrush:
        return QBrush(color)

    def outline_pen(self, color: QColor, width_px: float = 1.0) -> QPen:
        pen = QPen(color, width_px)
        pen.setCosmetic(True)
        return pen


def _offset(obj, dx: float, dy: float):
    if isinstance(obj, pymupdf.Point):
        return pymupdf.Point(obj.x + dx, obj.y + dy)
    if isinstance(obj, pymupdf.Rect):
        return pymupdf.Rect(obj.x0 + dx, obj.y0 + dy, obj.x1 + dx, obj.y1 + dy)
    if isinstance(obj, pymupdf.Quad):
        return pymupdf.Quad(*(pymupdf.Point(p.x + dx, p.y + dy) for p in (obj.ul, obj.ur, obj.ll, obj.lr)))
    raise TypeError(type(obj))
