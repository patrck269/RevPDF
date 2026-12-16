"""Select Object tool: select, move, resize, edit and delete comments.

Also installed as the Hand tool's annotation click hook: clicking a comment with the
Hand tool switches to this tool with that comment selected (and back to Hand when the
user clicks empty space or presses Esc).
"""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor, QGuiApplication
from PySide6.QtWidgets import QMenu

from revpdf.core import geometry
from revpdf.core.ops import annots
from revpdf.core.ops.annots import AnnotInfo
from revpdf.core.session import CommandError
from revpdf.ui.tools.annot_tools import (InlineEditor, disp, disp_rect_to_scene, pdf_on_page, qcolor)
from revpdf.ui.tools.base import Tool

RESIZABLE = {"Square", "Circle", "FreeText", "Stamp"}
HANDLE_PX = 7
_HANDLE_CURSORS = [Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor,
                   Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor,
                   Qt.CursorShape.SizeBDiagCursor, Qt.CursorShape.SizeHorCursor]


def page_annots(view, pno: int) -> list[AnnotInfo]:
    """Comments of a page, cached on the view per page revision."""
    cache = view.__dict__.setdefault("_annots_cache", {})
    rev = view.page_revision(pno)
    hit = cache.get(pno)
    if hit and hit[0] == rev:
        return hit[1]
    infos = annots.list_annots(view.doc, pno)
    cache[pno] = (rev, infos)
    return infos


def annot_at(view, pno, pt) -> AnnotInfo | None:
    if pno is None or pt is None:
        return None
    p = pymupdf.Point(pt)
    hits = [i for i in page_annots(view, pno) if p in i.rect]
    return hits[-1] if hits else None


def can_annotate(view) -> bool:
    return view.session.can(pymupdf.PDF_PERM_ANNOTATE)


def _handles(r: pymupdf.Rect) -> list[pymupdf.Point]:
    """Display-space handle centers: corners and edge midpoints, clockwise from top-left."""
    cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
    return [pymupdf.Point(r.x0, r.y0), pymupdf.Point(cx, r.y0), pymupdf.Point(r.x1, r.y0), pymupdf.Point(r.x1, cy),
            pymupdf.Point(r.x1, r.y1), pymupdf.Point(cx, r.y1), pymupdf.Point(r.x0, r.y1), pymupdf.Point(r.x0, cy)]


def resized(r: pymupdf.Rect, handle: int, p: pymupdf.Point, keep_aspect: bool) -> pymupdf.Rect:
    x0, y0, x1, y1 = r.x0, r.y0, r.x1, r.y1
    if handle in (0, 6, 7):
        x0 = p.x
    if handle in (2, 3, 4):
        x1 = p.x
    if handle in (0, 1, 2):
        y0 = p.y
    if handle in (4, 5, 6):
        y1 = p.y
    out = pymupdf.Rect(x0, y0, x1, y1)
    if keep_aspect and handle in (0, 2, 4, 6) and r.width and r.height:
        s = max(abs(out.width) / r.width, abs(out.height) / r.height)
        w, h = r.width * s, r.height * s
        ax = r.x1 if handle in (0, 6) else r.x0      # anchored corner
        ay = r.y1 if handle in (0, 2) else r.y0
        out = pymupdf.Rect(ax - w if handle in (0, 6) else ax, ay - h if handle in (0, 2) else ay,
                           ax if handle in (0, 6) else ax + w, ay if handle in (0, 2) else ay + h)
    out.normalize()
    if out.width < 4:
        out.x1 = out.x0 + 4
    if out.height < 4:
        out.y1 = out.y0 + 4
    return out


class SelectObjectTool(Tool):
    name = "select_object"
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, win=None, return_to_hand: bool = False):
        super().__init__(win)
        self.return_to_hand = return_to_hand
        self.sel: AnnotInfo | None = None
        self.editor: InlineEditor | None = None
        self._drag: str | None = None        # "move" | "resize"
        self._handle = -1
        self._start: pymupdf.Point | None = None   # PDF (move) / display (resize)
        self._cur: pymupdf.Point | None = None
        self._session = None

    # ------------------------------------------------------------------ lifecycle
    def activate(self, view) -> None:
        super().activate(view)
        self._session = view.session
        view.session.changed.connect(self._on_changed)
        if self.sel is not None:
            self._refresh()

    def deactivate(self) -> None:
        if self.editor is not None and not self.editor.done:
            self.editor.finish(True)
        self.editor = None
        if self._session is not None:
            try:
                self._session.changed.disconnect(self._on_changed)
            except (RuntimeError, TypeError):
                pass
        self._session = None
        self._drag = None
        super().deactivate()

    def _on_changed(self, _cs) -> None:
        self._refresh()

    def _refresh(self) -> None:
        if self.sel is None or self.view is None:
            return
        try:
            self.sel = annots.get_annot(self.view.doc, self.sel.pno, self.sel.xref) \
                if self.sel.pno < self.view.doc.page_count else None
        except CommandError:
            self.sel = None
        self.view.viewport().update()

    # ------------------------------------------------------------------ selection API
    def select(self, pno: int, xref: int) -> None:
        try:
            self.sel = annots.get_annot(self.view.doc, pno, xref)
        except CommandError:
            self.sel = None
        self.view.viewport().update()

    def clear(self) -> None:
        self.sel = None
        if self.view is not None:
            self.view.viewport().update()

    @property
    def selection(self) -> tuple[int, int] | None:
        return (self.sel.pno, self.sel.xref) if self.sel is not None else None

    def _disp_box(self, info: AnnotInfo | None = None) -> pymupdf.Rect:
        info = info or self.sel
        return geometry.to_display(self.view.page_geom(info.pno), info.box)

    def _handle_at(self, ev) -> int:
        if self.sel is None or self.sel.type not in RESIZABLE:
            return -1
        d = disp(self.view, self.sel.pno, pdf_on_page(self.view, self.sel.pno, ev))
        tol = (HANDLE_PX + 2) / self.view.zoom
        for i, h in enumerate(_handles(self._disp_box())):
            if abs(h.x - d.x) <= tol and abs(h.y - d.y) <= tol:
                return i
        return -1

    # ------------------------------------------------------------------ events
    def _leave_to_hand(self, ev, pno, pt) -> bool:
        self.sel = None
        if self.return_to_hand and self.win is not None:
            self.win.set_tool(None)
            hand = self.win.current_tool()
            if ev is not None:
                hand.mouse_press(ev, pno, pt)
            return True
        self.view.viewport().update()
        return True

    def mouse_press(self, ev, pno, pt) -> bool:
        if self.editor is not None and not self.editor.done:
            self.editor.finish(True)
            return True
        if ev.button() != Qt.MouseButton.LeftButton:
            if ev.button() == Qt.MouseButton.RightButton:
                hit = annot_at(self.view, pno, pt)
                if hit is not None:
                    self.select(hit.pno, hit.xref)
            return False
        h = self._handle_at(ev)
        if h >= 0 and can_annotate(self.view):
            self._drag, self._handle = "resize", h
            self._start = self._cur = disp(self.view, self.sel.pno, pdf_on_page(self.view, self.sel.pno, ev))
            return True
        hit = annot_at(self.view, pno, pt)
        if hit is None:
            return self._leave_to_hand(ev, pno, pt)
        self.sel = hit
        if can_annotate(self.view):
            self._drag = "move"
            self._start = self._cur = pymupdf.Point(pt)
        self.view.viewport().update()
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self._drag is not None and self.sel is not None:
            if self._drag == "move":
                self._cur = pdf_on_page(self.view, self.sel.pno, ev)
            else:
                self._cur = disp(self.view, self.sel.pno, pdf_on_page(self.view, self.sel.pno, ev))
            self.view.viewport().update()
            return True
        h = self._handle_at(ev)
        if h >= 0:
            self.view.viewport().setCursor(_HANDLE_CURSORS[h])
        elif annot_at(self.view, pno, pt) is not None:
            self.view.viewport().setCursor(Qt.CursorShape.SizeAllCursor if can_annotate(self.view)
                                           else Qt.CursorShape.PointingHandCursor)
        else:
            self.view.viewport().setCursor(self.cursor)
        return False

    def _move_delta(self) -> tuple[float, float]:
        return self._cur.x - self._start.x, self._cur.y - self._start.y

    def _resized_display(self, keep_aspect: bool) -> pymupdf.Rect:
        return resized(self._disp_box(), self._handle, self._cur, keep_aspect)

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._drag is None:
            return False
        drag, self._drag = self._drag, None
        info = self.sel
        if info is None or self._start is None or self._cur is None:
            return True
        if drag == "move":
            dx, dy = self._move_delta()
            if abs(dx) * self.view.zoom >= 1 or abs(dy) * self.view.zoom >= 1:
                self.run_command("Move Comment", lambda d: annots.move_annot(d, info.pno, info.xref, dx, dy))
        else:
            keep = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier) or info.type == "Stamp"
            new = self._resized_display(keep)
            if abs(new - self._disp_box()) * self.view.zoom >= 1:
                rect = geometry.to_pdf(self.view.page_geom(info.pno), new)
                self.run_command("Resize Comment", lambda d: annots.update_annot(d, info.pno, info.xref, rect=rect))
        self._start = self._cur = None
        self.view.viewport().update()
        return True

    def double_click(self, ev, pno, pt) -> bool:
        hit = annot_at(self.view, pno, pt)
        if hit is None:
            return False
        self.sel = hit
        self.edit_contents()
        return True

    def key_press(self, ev) -> bool:
        k = ev.key()
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.sel is not None:
            self.delete_selected()
            return True
        if k == Qt.Key.Key_Escape:
            if self.return_to_hand and self.win is not None:
                self.sel = None
                self.win.set_tool(None)
            else:
                self.clear()
            return True
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.sel is not None:
            self.edit_contents()
            return True
        return False

    # ------------------------------------------------------------------ actions
    def delete_selected(self) -> bool:
        info = self.sel
        if info is None or not can_annotate(self.view):
            return False
        self.sel = None
        ok = self.run_command("Delete Comment", lambda d: annots.delete_annot(d, info.pno, info.xref))
        self.view.viewport().update()
        return ok

    def edit_contents(self) -> None:
        info = self.sel
        if info is None or not can_annotate(self.view):
            return
        view = self.view
        if info.type == "FreeText":
            st = annots.read_style(view.doc, info.pno, info.xref)
            scene_rect = disp_rect_to_scene(view, info.pno, self._disp_box())
            font = st.fontsize
        else:
            z = view.zoom
            r = view.pdf_to_scene(info.pno, info.rect)
            scene_rect = QRectF(r.x0, r.y1 + 4 / z, 240 / z, 120 / z)
            st = annots.Style(fill=(1, 1, 0.85), text_color=(0, 0, 0))
            font = 13 / z

        def done(text):
            self.editor = None
            if text is not None and text != info.contents:
                self.run_command("Edit Comment", lambda d: annots.update_annot(d, info.pno, info.xref, contents=text))

        self.editor = InlineEditor(view, scene_rect, info.contents, font, done, color=qcolor(st.text_color),
                                   fill=qcolor(st.fill) if st.fill else None)

    def copy_text(self) -> None:
        info = self.sel
        if info is None:
            return
        text = info.contents
        if not text and info.type in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
            page = self.view.doc[info.pno]
            text = page.get_textbox(info.rect).strip()
        QGuiApplication.clipboard().setText(text)

    def properties(self) -> None:
        if self.sel is None or self.win is None:
            return
        from revpdf.ui.dialogs.annot_properties import edit_annot_properties

        edit_annot_properties(self.win, self.view, self.sel.pno, self.sel.xref)

    def context_menu(self, pno, pt):
        hit = annot_at(self.view, pno, pt)
        if hit is None:
            return None
        self.sel = hit
        self.view.viewport().update()
        menu = QMenu(self.view)
        editable = can_annotate(self.view)
        for text, fn, enabled in (("Properties…", self.properties, editable),
                                  ("Edit Text", self.edit_contents, editable),
                                  ("Copy Text", self.copy_text, True),
                                  ("Delete", self.delete_selected, editable)):
            a = QAction(text, menu)
            a.setEnabled(enabled)
            a.triggered.connect(lambda _c=False, f=fn: f())
            menu.addAction(a)
        return menu

    # ------------------------------------------------------------------ painting
    def paint(self, painter, view) -> None:
        info = self.sel
        if info is None or info.pno >= view.page_count():
            return
        box = self._disp_box()
        if self._drag == "move" and self._cur is not None:
            dx, dy = self._move_delta()
            moved = geometry.to_display(view.page_geom(info.pno), info.rect + (dx, dy, dx, dy))
            painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
            painter.setBrush(QColor(0, 120, 215, 40))
            painter.drawRect(disp_rect_to_scene(view, info.pno, moved))
        elif self._drag == "resize" and self._cur is not None:
            painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
            painter.setBrush(QColor(0, 120, 215, 40))
            painter.drawRect(disp_rect_to_scene(view, info.pno, self._resized_display(False)))
        pen = view.outline_pen(QColor(0, 120, 215), 1)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        outer = geometry.to_display(view.page_geom(info.pno), info.rect)
        painter.drawRect(disp_rect_to_scene(view, info.pno, outer))
        if info.type in RESIZABLE and can_annotate(view):
            painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
            painter.setBrush(QColor(255, 255, 255))
            s = HANDLE_PX / 2 / view.zoom
            for h in _handles(box):
                c = disp_rect_to_scene(view, info.pno, pymupdf.Rect(h.x, h.y, h.x, h.y)).center()
                painter.drawRect(QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s))


# ---------------------------------------------------------------------------- window integration
def selected_annot(win) -> tuple[int, int] | None:
    tool = win.current_tool()
    return tool.selection if isinstance(tool, SelectObjectTool) else None


def select_annot(win, pno: int, xref: int) -> SelectObjectTool:
    """Make the Select Object tool current with (pno, xref) selected."""
    tool = win.current_tool()
    if not isinstance(tool, SelectObjectTool):
        tool = SelectObjectTool(win, return_to_hand=True)
        win.set_tool(tool)
    tool.select(pno, xref)
    return tool


def install(win) -> None:
    """Hand tool hooks: clicking a comment selects it; hovering one shows a pointer."""

    def click(view, pno, pt, ev) -> bool:
        hit = annot_at(view, pno, pt)
        if hit is None:
            return False
        tool = SelectObjectTool(win, return_to_hand=True)
        win.set_tool(tool)
        tool.mouse_press(ev, pno, pt)
        return True

    def hover(view, pno, pt):
        return Qt.CursorShape.PointingHandCursor if annot_at(view, pno, pt) is not None else None

    win.annot_click_handler = click
    win.hover_cursors.append(hover)
