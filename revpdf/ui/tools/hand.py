"""Hand tool (H, default): pan, follow links, delegate clicks on fields/annotations."""
from __future__ import annotations

import os

import pymupdf
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from revpdf.core import geometry
from revpdf.ui.tools.base import Tool


def page_links(view, pno: int) -> list[dict]:
    """Links with 'rect' in unrotated PDF space, cached per page revision.

    PyMuPDF's get_links() reports 'from' in display (rotated) space.
    """
    cache = view.__dict__.setdefault("_links_cache", {})
    rev = view.page_revision(pno)
    hit = cache.get(pno)
    if hit and hit[0] == rev:
        return hit[1]
    page = view.doc[pno]
    links = []
    for ln in page.get_links():
        d = dict(ln)
        d["rect"] = geometry.to_pdf(page, pymupdf.Rect(ln["from"]))
        links.append(d)
    cache[pno] = (rev, links)
    return links


def link_at(view, pno, pt) -> dict | None:
    if pno is None:
        return None
    for ln in page_links(view, pno):
        if pymupdf.Point(pt) in ln["rect"]:
            return ln
    return None


def follow_link(view, ln: dict, parent=None) -> None:
    kind = ln.get("kind")
    if kind == pymupdf.LINK_GOTO and ln.get("page", -1) >= 0:
        to = ln.get("to")
        pt = None
        if to is not None:
            # 'to' is in unrotated page space of the target page
            pt = pymupdf.Point(to)
        view.goto(ln["page"], pt)
    elif kind == pymupdf.LINK_NAMED and ln.get("page", -1) >= 0:
        view.goto(ln["page"])
    elif kind == pymupdf.LINK_URI and ln.get("uri"):
        uri = ln["uri"]
        if QMessageBox.question(parent, "Open Web Link", f"Open this address in your browser?\n\n{uri}") == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl(uri))
    elif kind in (pymupdf.LINK_LAUNCH, pymupdf.LINK_GOTOR) and ln.get("file"):
        f = ln["file"]
        base = os.path.dirname(view.session.source_path or "") or os.getcwd()
        path = f if os.path.isabs(f) else os.path.join(base, f)
        if QMessageBox.question(parent, "Open File", f"Open this file?\n\n{path}") == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))


class HandTool(Tool):
    name = "hand"
    cursor = Qt.CursorShape.OpenHandCursor

    def __init__(self, win=None):
        super().__init__(win)
        self._press: QPoint | None = None
        self._scroll = (0, 0)
        self._link: dict | None = None
        self._moved = False

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if pno is not None and self.win is not None:
            for handler in (getattr(self.win, "form_click_handler", None), getattr(self.win, "annot_click_handler", None)):
                if handler is not None and handler(self.view, pno, pt, ev):
                    return True
        self._link = link_at(self.view, pno, pt)
        self._press = ev.position().toPoint()
        self._scroll = (self.view.horizontalScrollBar().value(), self.view.verticalScrollBar().value())
        self._moved = False
        self.view.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self._press is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            d = ev.position().toPoint() - self._press
            if d.manhattanLength() > 3:
                self._moved = True
            self.view.horizontalScrollBar().setValue(self._scroll[0] - d.x())
            self.view.verticalScrollBar().setValue(self._scroll[1] - d.y())
            return True
        over_link = link_at(self.view, pno, pt) is not None
        cur = None
        if self.win is not None and pno is not None:
            for hover in self.win.hover_cursors:
                cur = hover(self.view, pno, pt)
                if cur is not None:
                    break
        if over_link:
            self.view.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        elif cur is not None:
            self.view.viewport().setCursor(cur)
        else:
            self.view.viewport().setCursor(self.cursor)
        return False

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._press is None:
            return False
        self._press = None
        self.view.viewport().setCursor(self.cursor)
        if not self._moved and self._link is not None:
            follow_link(self.view, self._link, self.view)
        self._link = None
        return True
