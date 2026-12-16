"""Text selection tool (V) and the reusable TextSelector used by markup tools."""
from __future__ import annotations

import time

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu

from revpdf.core import textsel
from revpdf.ui.tools.base import Tool
from revpdf.ui.viewer.view import qpoly


def page_chars(view, pno: int) -> list[textsel.Char]:
    """Chars of a page, cached on the view per page revision."""
    cache = view.__dict__.setdefault("_chars_cache", {})
    rev = view.page_revision(pno)
    hit = cache.get(pno)
    if hit and hit[0] == rev:
        return hit[1]
    chars = textsel.page_chars(view.doc[pno])
    cache[pno] = (rev, chars)
    return chars


class TextSelector:
    """Drag/double/triple-click selection state on one page."""

    def __init__(self):
        self.pno: int | None = None
        self.start = 0
        self.end = -1
        self._anchor: pymupdf.Point | None = None
        self._dragging = False
        self._last_dbl = 0.0

    def clear(self) -> None:
        self.pno, self.start, self.end = None, 0, -1

    @property
    def active(self) -> bool:
        return self.pno is not None and self.end >= self.start

    def press(self, view, pno, pt) -> bool:
        if pno is None:
            self.clear()
            return False
        chars = page_chars(view, pno)
        if time.monotonic() - self._last_dbl < QApplication.doubleClickInterval() / 1000 and self.pno == pno and chars:
            idx = textsel.nearest(chars, pt)
            self.start, self.end = textsel.line_at(chars, idx)
            self._dragging = False
            return True
        self.pno = pno
        self._anchor = pymupdf.Point(pt)
        self.start, self.end = 0, -1
        self._dragging = True
        return True

    def move(self, view, pt) -> bool:
        if not self._dragging or self.pno is None or pt is None:
            return False
        chars = page_chars(view, self.pno)
        if not chars:
            return True
        self.start, self.end = textsel.select(chars, self._anchor, pt)
        return True

    def release(self, view, pt) -> bool:
        if not self._dragging:
            return False
        self.move(view, pt)
        self._dragging = False
        if self._anchor is not None and pt is not None and abs(self._anchor - pt) < 1.5:
            self.start, self.end = 0, -1  # plain click clears
        return True

    def double(self, view, pno, pt) -> bool:
        if pno is None:
            return False
        chars = page_chars(view, pno)
        if not chars:
            return False
        self.pno = pno
        self.start, self.end = textsel.word_at(chars, textsel.nearest(chars, pt))
        self._dragging = False
        self._last_dbl = time.monotonic()
        return True

    def select_page(self, view, pno: int) -> None:
        chars = page_chars(view, pno)
        self.pno = pno
        self.start, self.end = (0, len(chars) - 1)

    def text(self, view) -> str:
        if not self.active:
            return ""
        return textsel.selection_text(page_chars(view, self.pno), self.start, self.end)

    def quads(self, view) -> list[pymupdf.Quad]:
        if not self.active:
            return []
        return textsel.selection_quads(page_chars(view, self.pno), self.start, self.end)

    def paint(self, painter, view, color=QColor(0, 120, 215, 80)) -> None:
        if not self.active or self.pno >= view.page_count():
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for q in self.quads(view):
            painter.drawPolygon(qpoly(view.pdf_to_scene(self.pno, q)))


class SelectTextTool(Tool):
    name = "select_text"
    cursor = Qt.CursorShape.IBeamCursor

    def __init__(self, win=None):
        super().__init__(win)
        self.sel = TextSelector()

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        self.sel.press(self.view, pno, pt)
        self.view.viewport().update()
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if not (ev.buttons() & Qt.MouseButton.LeftButton) or self.sel.pno is None:
            return False
        if pno != self.sel.pno:
            pno, pt = self.view.nearest_page(ev.position())
            if pno != self.sel.pno:
                return True
        if self.sel.move(self.view, pt):
            self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if self.sel.pno is not None and pno != self.sel.pno:
            pno, pt = self.view.nearest_page(ev.position())
        self.sel.release(self.view, pt if pno == self.sel.pno else None)
        self.view.viewport().update()
        return True

    def double_click(self, ev, pno, pt) -> bool:
        ok = self.sel.double(self.view, pno, pt)
        self.view.viewport().update()
        return ok

    def key_press(self, ev) -> bool:
        if ev.matches(QKeySequence.StandardKey.Copy):
            self.copy()
            return True
        if ev.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all()
            return True
        if ev.key() == Qt.Key.Key_Escape:
            self.sel.clear()
            self.view.viewport().update()
            return True
        return False

    def select_all(self) -> None:
        self.sel.select_page(self.view, self.view.current_page)
        self.view.viewport().update()

    def copy(self) -> bool:
        text = self.sel.text(self.view)
        if text:
            QGuiApplication.clipboard().setText(text)
            return True
        return False

    def paint(self, painter, view) -> None:
        self.sel.paint(painter, view)

    def context_menu(self, pno, pt):
        if not self.sel.active:
            return None
        menu = QMenu(self.view)
        a = QAction("Copy", menu)
        a.triggered.connect(self.copy)
        menu.addAction(a)
        if self.win is not None:
            quads, text, sp = self.sel.quads(self.view), self.sel.text(self.view), self.sel.pno
            for factory in self.win.selection_actions:
                act = factory(sp, quads, text)
                if act is not None:
                    act.setParent(menu)
                    menu.addAction(act)
        return menu
