"""Form authoring tools: add fields by dragging, select/move/resize/delete fields."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QDialog, QMenu

from revpdf.core.ops import forms
from revpdf.ui.tools.base import Tool
from revpdf.ui.tools.form_fill import cached_fields, field_at, field_scene_rect, visible_pages

# default field size (display points) for a click without dragging
DEFAULT_SIZES = {
    "text": (150, 22), "checkbox": (14, 14), "radio": (14, 14), "combo": (150, 22),
    "list": (150, 60), "button": (80, 24), "signature": (180, 50),
}
FIELD_PEN = QColor(30, 90, 220)
FIELD_FILL = QColor(30, 90, 220, 28)
HANDLE_PX = 7
MIN_SIZE = 4.0


def show_field_properties(win, view, pno: int, xref: int) -> bool:
    """Run the Field Properties dialog and apply the changes as one command."""
    from revpdf.ui.dialogs.field_properties import FieldPropertiesDialog

    spec = forms.spec_of(view.doc, pno, xref)
    dlg = FieldPropertiesDialog(spec, win)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    new = dlg.spec()
    if new == spec:
        return False
    return win.run_command("Field Properties", lambda d: forms.update_field(d, pno, xref, new), session=view.session)


def _page_scene_rect(view, pno: int) -> QRectF:
    return view.items_[pno].sceneBoundingRect()


def _clamp(r: QRectF, bounds: QRectF) -> QRectF:
    r = QRectF(r)
    if r.width() > bounds.width():
        r.setWidth(bounds.width())
    if r.height() > bounds.height():
        r.setHeight(bounds.height())
    dx = max(bounds.left() - r.left(), 0) + min(bounds.right() - r.right(), 0)
    dy = max(bounds.top() - r.top(), 0) + min(bounds.bottom() - r.bottom(), 0)
    return r.translated(dx, dy)


def scene_rect_to_pdf(view, pno: int, r: QRectF) -> pymupdf.Rect:
    return view.scene_to_pdf(pno, pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))


class AddFieldTool(Tool):
    """Drag a rectangle (or click for a default size) to add a field of one kind."""

    edits_forms = True
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None, kind: str = "text"):
        super().__init__(win)
        self.kind = kind
        self.name = f"form_add_{kind}"
        self._pno: int | None = None
        self._start: QPointF | None = None
        self._cur: QPointF | None = None

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        self._pno = pno
        self._start = self._cur = self.view.mapToScene(ev.position().toPoint())
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self._start is None:
            return False
        self._cur = self.view.mapToScene(ev.position().toPoint())
        self.view.viewport().update()
        return True

    def _rect(self) -> QRectF:
        r = QRectF(self._start, self._cur).normalized()
        bounds = _page_scene_rect(self.view, self._pno)
        if r.width() * self.view.zoom < 4 and r.height() * self.view.zoom < 4:
            w, h = DEFAULT_SIZES[self.kind]
            r = QRectF(self._start.x(), self._start.y(), w, h)
            return _clamp(r, bounds)
        return r.intersected(bounds)

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._start is None:
            return False
        view, page = self.view, self._pno
        r = self._rect()
        self._start = self._cur = None
        view.viewport().update()
        if r.width() < MIN_SIZE or r.height() < MIN_SIZE:
            return True
        self.add_field(page, scene_rect_to_pdf(view, page, r))
        return True

    def add_field(self, pno: int, rect: pymupdf.Rect) -> int | None:
        """Add the field, select it and open its properties. Returns the new xref."""
        view, win = self.view, self.win
        spec = forms.FieldSpec(self.kind, rect=rect, caption="Button" if self.kind == "button" else "")
        if not self.run_command(f"Add {forms.KIND_LABELS[self.kind]}", lambda d: forms.add_field(d, pno, spec)):
            return None
        xref = forms.find_field(view.doc, pno, spec.name)
        if xref is None:
            return None
        sel = FieldSelectTool(win)
        if win is not None:
            win.set_tool(sel)
        else:
            view.set_tool(sel)
        sel.select(pno, xref)
        show_field_properties(win, view, pno, xref)
        return xref

    def paint(self, painter: QPainter, view) -> None:
        if self._start is None:
            return
        painter.setPen(view.outline_pen(FIELD_PEN, 1.0))
        painter.setBrush(FIELD_FILL)
        painter.drawRect(self._rect())


class FieldSelectTool(Tool):
    """Select, move (drag), resize (handles), delete (Del) and edit (double-click) fields."""

    name = "form_select"
    edits_forms = True
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, win=None):
        super().__init__(win)
        self.selected: tuple[int, int] | None = None
        self._drag: dict | None = None

    # ------------------------------------------------------------------ selection
    def selected_field(self) -> forms.FieldInfo | None:
        if self.selected is None or self.view is None:
            return None
        pno, xref = self.selected
        if pno >= self.view.page_count():
            return None
        return next((f for f in cached_fields(self.view, pno) if f.xref == xref), None)

    def select(self, pno: int | None, xref: int | None = None) -> None:
        self.selected = None if pno is None else (pno, xref)
        if self.view is not None:
            self.view.viewport().update()
        if self.win is not None:
            self.win.refresh_actions()

    def deactivate(self) -> None:
        self._drag = None
        super().deactivate()

    # ------------------------------------------------------------------ geometry
    def _handles(self, r: QRectF) -> list[QPointF]:
        cx, cy = r.center().x(), r.center().y()
        return [r.topLeft(), QPointF(cx, r.top()), r.topRight(), QPointF(r.right(), cy),
                r.bottomRight(), QPointF(cx, r.bottom()), r.bottomLeft(), QPointF(r.left(), cy)]

    def _handle_at(self, view_pos) -> int | None:
        f = self.selected_field()
        if f is None:
            return None
        for i, hp in enumerate(self._handles(field_scene_rect(self.view, f))):
            vp = self.view.mapFromScene(hp)
            if abs(vp.x() - view_pos.x()) <= HANDLE_PX and abs(vp.y() - view_pos.y()) <= HANDLE_PX:
                return i
        return None

    def _drag_rect(self, d: dict) -> QRectF:
        r = QRectF(d["rect"])
        delta = d["cur"] - d["start"]
        h = d["handle"]
        if h is None:
            return _clamp(r.translated(delta), _page_scene_rect(self.view, d["pno"]))
        left, top, right, bottom = r.left(), r.top(), r.right(), r.bottom()
        if h in (0, 6, 7):
            left += delta.x()
        if h in (2, 3, 4):
            right += delta.x()
        if h in (0, 1, 2):
            top += delta.y()
        if h in (4, 5, 6):
            bottom += delta.y()
        out = QRectF(QPointF(min(left, right), min(top, bottom)), QPointF(max(left, right), max(top, bottom)))
        return out.intersected(_page_scene_rect(self.view, d["pno"]))

    # ------------------------------------------------------------------ events
    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        pos = ev.position()
        handle = self._handle_at(pos)
        f = self.selected_field() if handle is not None else field_at(self.view, pno, pt)
        if f is None:
            self.select(None)
            return pno is not None
        self.select(f.pno, f.xref)
        sp = self.view.mapToScene(pos.toPoint())
        self._drag = {"pno": f.pno, "xref": f.xref, "handle": handle, "rect": field_scene_rect(self.view, f),
                      "start": sp, "cur": sp, "moved": False}
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self._drag is None:
            pos = ev.position()
            h = self._handle_at(pos)
            if h is not None:
                shapes = [Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor,
                          Qt.CursorShape.SizeHorCursor]
                self.view.viewport().setCursor(shapes[h % 4])
            elif field_at(self.view, pno, pt) is not None:
                self.view.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.view.viewport().setCursor(self.cursor)
            return False
        d = self._drag
        d["cur"] = self.view.mapToScene(ev.position().toPoint())
        if (d["cur"] - d["start"]).manhattanLength() * self.view.zoom > 2:
            d["moved"] = True
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        d = self._drag
        if d is None:
            return False
        self._drag = None
        self.view.viewport().update()
        if not d["moved"]:
            return True
        r = self._drag_rect(d)
        if r.width() < MIN_SIZE or r.height() < MIN_SIZE:
            return True
        rect = scene_rect_to_pdf(self.view, d["pno"], r)
        self.run_command("Move Field" if d["handle"] is None else "Resize Field",
                         lambda doc: forms.move_field(doc, d["pno"], d["xref"], rect))
        return True

    def double_click(self, ev, pno, pt) -> bool:
        f = field_at(self.view, pno, pt)
        if f is None:
            return False
        self.select(f.pno, f.xref)
        self.properties()
        return True

    def key_press(self, ev) -> bool:
        k = ev.key()
        if self.selected is None:
            return False
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete()
            return True
        if k == Qt.Key.Key_Escape:
            self.select(None)
            return True
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.properties()
            return True
        steps = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if k in steps:
            f = self.selected_field()
            if f is None:
                return False
            n = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            r = field_scene_rect(self.view, f).translated(steps[k][0] * n, steps[k][1] * n)
            r = _clamp(r, _page_scene_rect(self.view, f.pno))
            rect = scene_rect_to_pdf(self.view, f.pno, r)
            self.run_command("Move Field", lambda doc: forms.move_field(doc, f.pno, f.xref, rect))
            return True
        return False

    def context_menu(self, pno, pt):
        f = field_at(self.view, pno, pt)
        if f is None:
            return None
        self.select(f.pno, f.xref)
        menu = QMenu(self.view)
        menu.addAction("Properties…", self.properties)
        menu.addAction("Delete", self.delete)
        return menu

    # ------------------------------------------------------------------ commands
    def properties(self) -> None:
        f = self.selected_field()
        if f is not None:
            show_field_properties(self.win, self.view, f.pno, f.xref)

    def delete(self) -> None:
        f = self.selected_field()
        if f is None:
            return
        if self.run_command("Delete Field", lambda d: forms.delete_field(d, f.pno, f.xref)):
            self.select(None)

    # ------------------------------------------------------------------ painting
    def paint(self, painter: QPainter, view) -> None:
        font = QFont("Arial")
        font.setPixelSize(7)
        painter.setFont(font)
        sel = self.selected_field()
        for pno in visible_pages(view):
            for f in cached_fields(view, pno):
                r = field_scene_rect(view, f)
                if self._drag is not None and (f.pno, f.xref) == (self._drag["pno"], self._drag["xref"]) \
                        and self._drag["moved"]:
                    r = self._drag_rect(self._drag)
                painter.setPen(view.outline_pen(FIELD_PEN, 2.0 if f is sel else 1.0))
                painter.setBrush(FIELD_FILL)
                painter.drawRect(r)
                painter.setPen(FIELD_PEN)
                painter.drawText(r.adjusted(1, 0, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
                                 | Qt.TextFlag.TextDontClip, f.name)
        if sel is not None and (self._drag is None or not self._drag["moved"]):
            r = field_scene_rect(view, sel)
            s = HANDLE_PX / max(view.zoom, 1e-6)
            painter.setPen(view.outline_pen(FIELD_PEN, 1.0))
            painter.setBrush(QColor(255, 255, 255))
            for hp in self._handles(r):
                painter.drawRect(QRectF(hp.x() - s / 2, hp.y() - s / 2, s, s))
