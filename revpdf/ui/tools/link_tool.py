"""Link tool: drag to create a link, click to select, drag to move, double-click to edit, Del deletes."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QMenu

from revpdf.core import geometry
from revpdf.core.ops import links as link_ops
from revpdf.ui import icons
from revpdf.ui.tools.base import Tool
from revpdf.ui.viewer.view import qrect

DRAG_PX = 3
MIN_SIZE = 4.0


def _target(ln: dict) -> dict:
    return {k: ln[k] for k in ("kind", "page", "to", "uri", "file") if k in ln}


class LinkTool(Tool):
    name = "link"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None):
        super().__init__(win)
        self._cache: dict[int, tuple[int, list[dict]]] = {}
        self.sel: tuple[int, dict] | None = None
        self.drag: dict | None = None
        # prompt hook: (view, target|None) -> target|None; tests replace it
        self.ask = self._ask

    def deactivate(self) -> None:
        self.sel = None
        self.drag = None
        super().deactivate()

    def links(self, pno: int) -> list[dict]:
        rev = self.view.page_revision(pno)
        hit = self._cache.get(pno)
        if hit and hit[0] == rev:
            return hit[1]
        lst = link_ops.list_links(self.view.doc[pno])
        self._cache[pno] = (rev, lst)
        return lst

    def _hit(self, pno, pt) -> dict | None:
        if pno is None or pt is None:
            return None
        for ln in reversed(self.links(pno)):
            if pymupdf.Point(pt) in ln["rect"]:
                return ln
        return None

    def _disp_pt(self, ev, pno: int) -> pymupdf.Point:
        sp = self.view.mapToScene(ev.position().toPoint())
        pos = self.view.items_[pno].pos()
        return pymupdf.Point(sp.x() - pos.x(), sp.y() - pos.y())

    def _ask(self, view, target):
        from revpdf.ui.dialogs.link import ask_link

        return ask_link(self.win or view, view, target)

    # mouse ---------------------------------------------------------------------
    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return ev.button() == Qt.MouseButton.LeftButton
        dp = self._disp_pt(ev, pno)
        ln = self._hit(pno, pt)
        g = self.view.page_geom(pno)
        if ln is not None:
            self.sel = (pno, ln)
            orig = geometry.to_display(g, ln["rect"])
            self.drag = {"kind": "move", "pno": pno, "start": dp, "orig": orig, "cur": orig, "moved": False}
        else:
            self.sel = None
            self.drag = {"kind": "new", "pno": pno, "start": dp, "cur": pymupdf.Rect(dp, dp), "moved": False}
        self.view.viewport().update()
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        d = self.drag
        if d is None:
            self.view.viewport().setCursor(Qt.CursorShape.SizeAllCursor if self._hit(pno, pt) else self.cursor)
            return False
        dp = self._disp_pt(ev, d["pno"])
        delta = dp - d["start"]
        if not d["moved"] and max(abs(delta.x), abs(delta.y)) * self.view.zoom < DRAG_PX:
            return True
        d["moved"] = True
        if d["kind"] == "move":
            d["cur"] = d["orig"] + (delta.x, delta.y, delta.x, delta.y)
        else:
            r = pymupdf.Rect(d["start"], dp)
            r.normalize()
            d["cur"] = r
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        d = self.drag
        if d is None or ev.button() != Qt.MouseButton.LeftButton:
            return False
        self.drag = None
        self.view.viewport().update()
        if not d["moved"]:
            return True
        p = d["pno"]
        rect = geometry.to_pdf(self.view.page_geom(p), d["cur"])
        if d["kind"] == "new":
            if rect.width < MIN_SIZE or rect.height < MIN_SIZE:
                return True
            self.create(p, rect)
        elif self.sel is not None:
            ln = self.sel[1]
            self._run("Move Link", lambda doc: link_ops.update_link(doc, p, ln["xref"], rect, _target(ln)), p, rect)
        return True

    def double_click(self, ev, pno, pt) -> bool:
        ln = self._hit(pno, pt)
        if ln is None:
            return False
        self.sel = (pno, ln)
        self.edit_selected()
        return True

    # operations ----------------------------------------------------------------
    def _run(self, label, fn, pno=None, rect=None) -> bool:
        ok = self.run_command(label, fn)
        self.sel = None
        if ok and pno is not None and self.view is not None and pno < self.view.page_count():
            for ln in self.links(pno):
                if abs(ln["rect"] - rect) < 1.0:
                    self.sel = (pno, ln)
        if self.view is not None:
            self.view.viewport().update()
        return ok

    def create(self, pno: int, rect: pymupdf.Rect) -> bool:
        target = self.ask(self.view, None)
        if target is None:
            return False
        return self._run("Add Link", lambda doc: link_ops.add_link(doc, pno, rect, target), pno, rect)

    def edit_selected(self) -> bool:
        if self.sel is None:
            return False
        pno, ln = self.sel
        target = self.ask(self.view, _target(ln))
        if target is None:
            return False
        rect = ln["rect"]
        return self._run("Edit Link", lambda doc: link_ops.update_link(doc, pno, ln["xref"], rect, target), pno, rect)

    def delete_selected(self) -> bool:
        if self.sel is None:
            return False
        pno, ln = self.sel
        return self._run("Delete Link", lambda doc: link_ops.delete_link(doc, pno, ln["xref"]))

    def key_press(self, ev) -> bool:
        if ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.sel is not None:
            self.delete_selected()
            return True
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.sel is not None:
            self.edit_selected()
            return True
        if ev.key() == Qt.Key.Key_Escape and self.sel is not None:
            self.sel = None
            self.view.viewport().update()
            return True
        return False

    def context_menu(self, pno, pt):
        ln = self._hit(pno, pt)
        if ln is None:
            return None
        self.sel = (pno, ln)
        self.view.viewport().update()
        menu = QMenu(self.view)
        for text, ic, fn in (("Edit Link…", "link", self.edit_selected), ("Delete Link", "trash-2", self.delete_selected)):
            a = QAction(icons.icon(ic), text, menu)
            a.triggered.connect(lambda _c=False, f=fn: f())
            menu.addAction(a)
        return menu

    def paint(self, painter, view) -> None:
        vis = view.mapToScene(view.viewport().rect()).boundingRect()
        pen = view.outline_pen(QColor(0, 90, 200, 170), 1)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(pen)
        for it in view.items_:
            if it.isVisible() and it.sceneBoundingRect().intersects(vis):
                for ln in self.links(it.pno):
                    painter.drawRect(qrect(view.pdf_to_scene(it.pno, ln["rect"])))
        if self.sel is not None and self.sel[0] < view.page_count():
            painter.setPen(view.outline_pen(QColor(0, 90, 200), 2))
            painter.setBrush(QColor(0, 90, 200, 40))
            painter.drawRect(qrect(view.pdf_to_scene(self.sel[0], self.sel[1]["rect"])))
        d = self.drag
        if d is not None and d["moved"]:
            pos = view.items_[d["pno"]].pos()
            c = d["cur"]
            painter.setPen(pen)
            painter.setBrush(QColor(0, 90, 200, 30))
            painter.drawRect(QRectF(c.x0 + pos.x(), c.y0 + pos.y(), c.width, c.height))
