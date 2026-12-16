"""Comment (annotation) creation tools, per-tool default styles and the inline text editor."""
from __future__ import annotations

import math
from typing import Callable

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import QFileDialog, QFrame, QPlainTextEdit

from revpdf.core import geometry
from revpdf.core.ops import annots
from revpdf.core.ops.annots import Style
from revpdf.settings import settings
from revpdf.ui.tools.base import Tool
from revpdf.ui.tools.select_text import TextSelector
from revpdf.ui.viewer.view import qrect

TOOL_DEFAULTS: dict[str, Style] = {
    "highlight": Style(stroke=(1, 1, 0)),
    "underline": Style(stroke=(0, 0.6, 0)),
    "strikeout": Style(stroke=(1, 0, 0)),
    "squiggly": Style(stroke=(1, 0, 0)),
    "note": Style(stroke=(1, 0.82, 0)),
    "caret": Style(stroke=(0, 0, 1)),
    "textbox": Style(stroke=(0, 0, 0), width=1, fontsize=11, text_color=(0, 0, 0)),
    "typewriter": Style(stroke=None, width=0, fontsize=11, text_color=(0, 0, 0)),
    "callout": Style(stroke=(0, 0, 0), width=1, fontsize=11, text_color=(0, 0, 0),
                     line_ends=(0, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)),
    "line": Style(),
    "arrow": Style(line_ends=(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)),
    "rect": Style(),
    "ellipse": Style(),
    "polygon": Style(),
    "polyline": Style(),
    "cloud": Style(),
    "ink": Style(stroke=(0, 0, 1), width=2),
    "stamp": Style(),
    "attach": Style(),
}
TEXT_KINDS = ("textbox", "typewriter", "callout")
_QT_FAMILY = {"helv": "Arial", "tiro": "Times New Roman", "cour": "Courier New"}


def tool_style(kind: str) -> Style:
    """Default style of a comment tool: saved settings over the built-in defaults."""
    return Style.from_dict(settings.tool_style(kind), base=TOOL_DEFAULTS.get(kind, Style()))


def set_tool_style(kind: str, style: Style) -> None:
    settings.set_tool_style(kind, style.to_dict())


def qcolor(c, alpha: int = 255) -> QColor:
    if not c:
        return QColor(0, 0, 0, 0)
    if len(c) == 1:
        c = (c[0], c[0], c[0])
    return QColor.fromRgbF(float(c[0]), float(c[1]), float(c[2]), alpha / 255)


# ---------------------------------------------------------------------------- coordinate helpers
def disp(view, pno: int, pt) -> pymupdf.Point:
    """Unrotated PDF point -> display point on that page."""
    return geometry.to_display(view.page_geom(pno), pymupdf.Point(pt))


def disp_to_scene(view, pno: int, d) -> QPointF:
    p = view.pdf_to_scene(pno, geometry.to_pdf(view.page_geom(pno), pymupdf.Point(d)))
    return QPointF(p.x, p.y)


def disp_rect_to_scene(view, pno: int, r: pymupdf.Rect) -> QRectF:
    return qrect(view.pdf_to_scene(pno, geometry.to_pdf(view.page_geom(pno), pymupdf.Rect(r))))


def pdf_on_page(view, pno: int, ev) -> pymupdf.Point:
    """Event position in the unrotated space of a given page, even outside that page."""
    sp = view.mapToScene(ev.position().toPoint())
    return view.scene_to_pdf(pno, pymupdf.Point(sp.x(), sp.y()))


def clamp_to_page(view, pno: int, d: pymupdf.Point) -> pymupdf.Point:
    g = view.page_geom(pno)
    return pymupdf.Point(min(max(d.x, 0), g.w), min(max(d.y, 0), g.h))


# ---------------------------------------------------------------------------- inline editor
class InlineEditor(QPlainTextEdit):
    """Plain-text editor placed in the view's scene (zooms with the page).

    Ctrl+Enter or clicking away commits, Esc cancels. on_done(text | None) runs once.
    """

    def __init__(self, view, scene_rect: QRectF, text: str, font_size: float, on_done: Callable[[str | None], None],
                 *, family: str = "Arial", color: QColor | None = None, fill: QColor | None = None):
        super().__init__()
        self.view = view
        self.on_done = on_done
        self.done = False
        self.setPlainText(text)
        f = QFont(family)
        f.setPixelSize(max(1, round(font_size)))  # scene units are points
        self.setFont(f)
        self.setFrameShape(QFrame.Shape.Box)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bg = fill if fill is not None and fill.alpha() else QColor(255, 255, 240)
        fg = color if color is not None else QColor(0, 0, 0)
        self.setStyleSheet(f"QPlainTextEdit {{ background: {bg.name()}; color: {fg.name()}; "
                           f"border: 1px solid #0078d7; padding: 0px; }}")
        self.document().setDocumentMargin(2)
        self.resize(max(20, round(scene_rect.width())), max(12, round(scene_rect.height())))
        self.proxy = view.scene().addWidget(self)
        self.proxy.setZValue(1000)
        self.proxy.setPos(scene_rect.topLeft())
        view.setFocus()
        self.proxy.setFocus()
        self.setFocus()
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.setTextCursor(cur)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            QTimer.singleShot(0, lambda: self.finish(False))
            return
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            QTimer.singleShot(0, lambda: self.finish(True))
            return
        super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if ev.reason() in (Qt.FocusReason.MouseFocusReason, Qt.FocusReason.TabFocusReason,
                           Qt.FocusReason.BacktabFocusReason):
            QTimer.singleShot(0, lambda: self.finish(True))

    def finish(self, commit: bool) -> None:
        if self.done:
            return
        self.done = True
        text = self.toPlainText() if commit else None
        view = self.view
        scene = self.proxy.scene()
        if scene is not None:
            scene.removeItem(self.proxy)
        self.proxy.deleteLater()
        try:
            view.setFocus()
        except RuntimeError:
            pass
        self.on_done(text)


# ---------------------------------------------------------------------------- base
class AnnotTool(Tool):
    """Base for comment tools: `kind` keys the default style and the tool name."""

    cursor = Qt.CursorShape.CrossCursor
    label = "Comment"

    def __init__(self, win=None, kind: str = ""):
        super().__init__(win)
        self.kind = kind
        self.name = f"annot_{kind}"
        self.editor: InlineEditor | None = None

    @property
    def style(self) -> Style:
        return tool_style(self.kind)

    @property
    def author(self) -> str:
        return settings.author

    def deactivate(self) -> None:
        self.finish_pending()
        super().deactivate()

    def finish_pending(self) -> None:
        if self.editor is not None and not self.editor.done:
            self.editor.finish(True)
        self.editor = None

    def _editor_open(self) -> bool:
        return self.editor is not None and not self.editor.done

    def mouse_press(self, ev, pno, pt) -> bool:
        if self._editor_open():
            self.finish_pending()
            return True
        return False

    def open_editor(self, scene_rect: QRectF, text: str, on_done, style: Style | None = None) -> InlineEditor:
        st = style or self.style

        def done(t):
            self.editor = None
            on_done(t)

        self.editor = InlineEditor(self.view, scene_rect, text, st.fontsize, done,
                                   family=_QT_FAMILY.get(st.fontname, "Arial"), color=qcolor(st.text_color),
                                   fill=qcolor(st.fill) if st.fill else None)
        return self.editor

    def add(self, label: str, fn) -> bool:
        return self.run_command(label, fn)

    def paint_pen(self, view, style: Style | None = None) -> QPen:
        st = style or self.style
        pen = QPen(qcolor(st.stroke or (0, 0, 0)), max(st.width, 0.5))
        pen.setCosmetic(False)
        return pen


# ---------------------------------------------------------------------------- markup
class MarkupTool(AnnotTool):
    cursor = Qt.CursorShape.IBeamCursor
    LABELS = {"highlight": "Highlight", "underline": "Underline", "strikeout": "Strikethrough", "squiggly": "Squiggly"}

    def __init__(self, win=None, kind: str = "highlight"):
        super().__init__(win, kind)
        self.label = self.LABELS[kind]
        self.sel = TextSelector()

    def activate(self, view) -> None:
        super().activate(view)
        self.sel.clear()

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
        self._commit()
        return True

    def double_click(self, ev, pno, pt) -> bool:
        ok = self.sel.double(self.view, pno, pt)
        self.view.viewport().update()
        return ok

    def _commit(self) -> None:
        if self.sel.active:
            pno, quads, style = self.sel.pno, self.sel.quads(self.view), self.style
            self.sel.clear()
            if quads:
                self.add(self.label, lambda d: annots.add_markup(d, pno, self.kind, quads, style, self.author))
        self.view.viewport().update()

    def key_press(self, ev) -> bool:
        if ev.key() == Qt.Key.Key_Escape:
            self.sel.clear()
            self.view.viewport().update()
            return True
        return False

    def paint(self, painter, view) -> None:
        self.sel.paint(painter, view, qcolor(self.style.stroke or (1, 1, 0), 110))


# ---------------------------------------------------------------------------- click tools
class NoteTool(AnnotTool):
    label = "Sticky Note"

    def __init__(self, win=None):
        super().__init__(win, "note")

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        z = self.view.zoom
        sp = self.view.pdf_to_scene(pno, pymupdf.Point(pt))
        rect = QRectF(sp.x + 4 / z, sp.y + 4 / z, 240 / z, 120 / z)
        editor_style = Style(fontsize=13 / z, fill=(1, 1, 0.85))
        style = self.style

        def done(text):
            if text is not None:
                self.add(self.label, lambda d: annots.add_note(d, pno, pt, text, style, self.author))

        self.open_editor(rect, "", done, editor_style)
        return True


class CaretTool(AnnotTool):
    label = "Insert Text"

    def __init__(self, win=None):
        super().__init__(win, "caret")

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        style = self.style
        self.add(self.label, lambda d: annots.add_caret(d, pno, pt, style, self.author))
        return True


def pick_attachment(parent) -> str | None:
    path, _ = QFileDialog.getOpenFileName(parent, "Attach File", "", "All files (*)")
    return path or None


class AttachTool(AnnotTool):
    label = "Attach File"
    picker: Callable = staticmethod(pick_attachment)

    def __init__(self, win=None):
        super().__init__(win, "attach")

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        path = self.picker(self.view)
        if path:
            self.add(self.label, lambda d: annots.add_file_attachment(d, pno, pt, path, self.author))
        return True


class StampTool(AnnotTool):
    """Click places a stamp 150 pt wide: a STAMP_* id, or (png bytes, height/width)."""

    label = "Stamp"

    def __init__(self, win=None, stamp: int | tuple[bytes, float] = pymupdf.STAMP_Approved):
        super().__init__(win, "stamp")
        self.stamp = stamp

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        if isinstance(self.stamp, tuple):
            data, aspect = self.stamp
            w, h = 150.0, 150.0 * aspect
        else:
            data, w, h = self.stamp, 150.0, 50.0
        c = disp(self.view, pno, pt)
        g = self.view.page_geom(pno)
        x0 = min(max(c.x - w / 2, 0), max(g.w - w, 0))
        y0 = min(max(c.y - h / 2, 0), max(g.h - h, 0))
        rect = geometry.to_pdf(g, pymupdf.Rect(x0, y0, x0 + w, y0 + h))
        self.add(self.label, lambda d: annots.add_stamp(d, pno, rect, data, self.author))
        return True


# ---------------------------------------------------------------------------- text boxes
class TextBoxTool(AnnotTool):
    """textbox: drag a box; typewriter: click; callout: click the tip, then drag the box."""

    LABELS = {"textbox": "Text Box", "typewriter": "Typewriter", "callout": "Callout"}

    def __init__(self, win=None, kind: str = "textbox"):
        super().__init__(win, kind)
        self.label = self.LABELS[kind]
        self.cursor = Qt.CursorShape.IBeamCursor if kind == "typewriter" else Qt.CursorShape.CrossCursor
        self.pno: int | None = None
        self.tip: pymupdf.Point | None = None   # display space
        self.a: pymupdf.Point | None = None     # display space
        self.b: pymupdf.Point | None = None

    def activate(self, view) -> None:
        super().activate(view)
        self.pno = self.tip = self.a = self.b = None

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if self.kind == "callout" and self.tip is not None:
            p = clamp_to_page(self.view, self.pno, disp(self.view, self.pno, pdf_on_page(self.view, self.pno, ev)))
            self.a = self.b = p
            return True
        if pno is None:
            return False
        self.pno = pno
        d = disp(self.view, pno, pt)
        if self.kind == "callout":
            self.tip = d
            self.b = d
        elif self.kind == "typewriter":
            self._open(pymupdf.Rect(d.x, d.y, d.x + 250, d.y + self.style.fontsize * 1.6 + 4))
        else:
            self.a = self.b = d
        self.view.viewport().update()
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self.pno is None or (self.a is None and self.tip is None):
            return False
        self.b = clamp_to_page(self.view, self.pno, disp(self.view, self.pno, pdf_on_page(self.view, self.pno, ev)))
        self.view.viewport().update()
        return self.a is not None

    def mouse_release(self, ev, pno, pt) -> bool:
        if self.a is None or self.pno is None:
            return False
        b = clamp_to_page(self.view, self.pno, disp(self.view, self.pno, pdf_on_page(self.view, self.pno, ev)))
        r = pymupdf.Rect(self.a, b)
        r.normalize()
        if r.width < 12 or r.height < 10:  # plain click: default size
            g = self.view.page_geom(self.pno)
            x0, y0 = min(self.a.x, g.w - 200), min(self.a.y, g.h - 40)
            r = pymupdf.Rect(max(x0, 0), max(y0, 0), max(x0, 0) + 200, max(y0, 0) + 40)
        self.a = self.b = None
        self._open(r)
        return True

    def _open(self, r: pymupdf.Rect) -> None:
        pno, tip, style = self.pno, self.tip, self.style
        view = self.view
        scene_rect = disp_rect_to_scene(view, pno, r)

        def done(text):
            self.pno = self.tip = None
            if view.tool is self:
                view.viewport().update()
            if not text or not text.strip():
                return
            g = view.page_geom(pno)
            box = pymupdf.Rect(r)
            if self.kind == "typewriter":
                lines = text.split("\n")
                w = max(pymupdf.get_text_length(ln, "helv", style.fontsize) for ln in lines) * 1.05 + 8
                box = pymupdf.Rect(r.x0, r.y0, r.x0 + w, r.y0 + len(lines) * style.fontsize * 1.3 + 6)
            callout = None
            if tip is not None:
                cands = [pymupdf.Point(box.x0, (box.y0 + box.y1) / 2), pymupdf.Point(box.x1, (box.y0 + box.y1) / 2),
                         pymupdf.Point((box.x0 + box.x1) / 2, box.y0), pymupdf.Point((box.x0 + box.x1) / 2, box.y1)]
                end = min(cands, key=lambda p: abs(p - tip))
                callout = [geometry.to_pdf(g, tip), geometry.to_pdf(g, end)]
            rect = geometry.to_pdf(g, box)
            border = self.kind != "typewriter"
            self.run_command(self.label, lambda d: annots.add_freetext(
                d, pno, rect, text, style, self.author, callout=callout, border=border))

        self.open_editor(scene_rect, "", done, style)

    def key_press(self, ev) -> bool:
        if ev.key() == Qt.Key.Key_Escape and (self.tip is not None or self.a is not None):
            self.pno = self.tip = self.a = self.b = None
            self.view.viewport().update()
            return True
        return False

    def paint(self, painter, view) -> None:
        if self.pno is None or self.pno >= view.page_count():
            return
        painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
        if self.tip is not None and self.b is not None:
            painter.drawLine(disp_to_scene(view, self.pno, self.tip), disp_to_scene(view, self.pno, self.b))
        if self.a is not None and self.b is not None:
            painter.setBrush(QColor(0, 120, 215, 30))
            painter.drawRect(disp_rect_to_scene(view, self.pno, pymupdf.Rect(self.a, self.b)))


# ---------------------------------------------------------------------------- shapes
def constrain(kind: str, a: pymupdf.Point, b: pymupdf.Point) -> pymupdf.Point:
    """Shift: 45° steps for lines, squares/circles for boxes (display space)."""
    dx, dy = b.x - a.x, b.y - a.y
    if kind in ("line", "arrow", "polygon", "polyline", "cloud"):
        ang = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
        r = math.hypot(dx, dy)
        return pymupdf.Point(a.x + r * math.cos(ang), a.y + r * math.sin(ang))
    s = max(abs(dx), abs(dy))
    return pymupdf.Point(a.x + math.copysign(s, dx or 1), a.y + math.copysign(s, dy or 1))


class ShapeTool(AnnotTool):
    LABELS = {"line": "Line", "arrow": "Arrow", "rect": "Rectangle", "ellipse": "Ellipse"}

    def __init__(self, win=None, kind: str = "rect"):
        super().__init__(win, kind)
        self.label = self.LABELS[kind]
        self.pno: int | None = None
        self.a: pymupdf.Point | None = None   # display space
        self.b: pymupdf.Point | None = None

    def activate(self, view) -> None:
        super().activate(view)
        self.pno = self.a = self.b = None

    def _point(self, ev) -> pymupdf.Point:
        b = clamp_to_page(self.view, self.pno, disp(self.view, self.pno, pdf_on_page(self.view, self.pno, ev)))
        if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            b = clamp_to_page(self.view, self.pno, constrain(self.kind, self.a, b))
        return b

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        self.pno = pno
        self.a = self.b = disp(self.view, pno, pt)
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self.a is None:
            return False
        self.b = self._point(ev)
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if self.a is None or ev.button() != Qt.MouseButton.LeftButton:
            return False
        a, b, p = self.a, self._point(ev), self.pno
        self.a = self.b = self.pno = None
        self.view.viewport().update()
        if abs(b - a) < 3 or (self.kind in ("rect", "ellipse") and (abs(b.x - a.x) < 2 or abs(b.y - a.y) < 2)):
            return True
        g = self.view.page_geom(p)
        pts = [geometry.to_pdf(g, a), geometry.to_pdf(g, b)]
        style = self.style
        self.add(self.label, lambda d: annots.add_shape(d, p, self.kind, pts, style, self.author))
        return True

    def paint(self, painter, view) -> None:
        if self.a is None or self.b is None or self.pno is None:
            return
        painter.setPen(self.paint_pen(view))
        painter.setBrush(qcolor(self.style.fill, 120) if self.style.fill else Qt.BrushStyle.NoBrush)
        if self.kind in ("line", "arrow"):
            painter.drawLine(disp_to_scene(view, self.pno, self.a), disp_to_scene(view, self.pno, self.b))
            return
        r = disp_rect_to_scene(view, self.pno, pymupdf.Rect(self.a, self.b))
        if self.kind == "rect":
            painter.drawRect(r)
        else:
            painter.drawEllipse(r)


class PolyTool(AnnotTool):
    """Click vertices; double-click or Enter finishes; Backspace removes the last; Esc cancels."""

    LABELS = {"polygon": "Polygon", "polyline": "Polyline", "cloud": "Cloud"}

    def __init__(self, win=None, kind: str = "polygon"):
        super().__init__(win, kind)
        self.label = self.LABELS[kind]
        self.pno: int | None = None
        self.pts: list[pymupdf.Point] = []    # display space
        self.hover: pymupdf.Point | None = None

    def activate(self, view) -> None:
        super().activate(view)
        self.pno, self.pts, self.hover = None, [], None

    def deactivate(self) -> None:
        self.pno, self.pts, self.hover = None, [], None
        super().deactivate()

    def _point(self, ev) -> pymupdf.Point:
        p = clamp_to_page(self.view, self.pno, disp(self.view, self.pno, pdf_on_page(self.view, self.pno, ev)))
        if self.pts and ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            p = clamp_to_page(self.view, self.pno, constrain(self.kind, self.pts[-1], p))
        return p

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if self.pno is None:
            if pno is None:
                return False
            self.pno = pno
        p = self._point(ev)
        if not self.pts or abs(p - self.pts[-1]) > 1:
            self.pts.append(p)
        self.view.viewport().update()
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self.pno is None:
            return False
        self.hover = self._point(ev)
        self.view.viewport().update()
        return False

    def double_click(self, ev, pno, pt) -> bool:
        if self.pno is None:
            return False
        self.finish()
        return True

    def finish(self) -> None:
        need = 2 if self.kind == "polyline" else 3
        pno, pts = self.pno, list(self.pts)
        self.pno, self.pts, self.hover = None, [], None
        self.view.viewport().update()
        if pno is None or len(pts) < need:
            return
        g = self.view.page_geom(pno)
        pdf_pts = [geometry.to_pdf(g, p) for p in pts]
        style = self.style
        self.add(self.label, lambda d: annots.add_shape(d, pno, self.kind, pdf_pts, style, self.author))

    def key_press(self, ev) -> bool:
        if self.pno is None:
            return False
        k = ev.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()
        elif k == Qt.Key.Key_Escape:
            self.pno, self.pts, self.hover = None, [], None
        elif k == Qt.Key.Key_Backspace and self.pts:
            self.pts.pop()
            if not self.pts:
                self.pno = None
        else:
            return False
        self.view.viewport().update()
        return True

    def paint(self, painter, view) -> None:
        if self.pno is None or not self.pts:
            return
        pts = [disp_to_scene(view, self.pno, p) for p in self.pts]
        if self.hover is not None:
            pts.append(disp_to_scene(view, self.pno, self.hover))
        painter.setPen(self.paint_pen(view))
        path = QPainterPath(pts[0])
        for p in pts[1:]:
            path.lineTo(p)
        if self.kind != "polyline" and len(pts) > 2:
            path.closeSubpath()
        painter.drawPath(path)
        painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
        s = 3 / view.zoom
        for p in pts[:len(self.pts)]:
            painter.drawRect(QRectF(p.x() - s, p.y() - s, 2 * s, 2 * s))


class InkTool(AnnotTool):
    """Freehand drawing; strokes within 1 s of each other join one annotation."""

    label = "Draw"
    JOIN_MS = 1000

    def __init__(self, win=None):
        super().__init__(win, "ink")
        self.cursor = Qt.CursorShape.CrossCursor
        self.pno: int | None = None
        self.strokes: list[list[pymupdf.Point]] = []   # unrotated PDF space
        self.drawing = False
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.commit)

    def activate(self, view) -> None:
        super().activate(view)
        self.pno, self.strokes, self.drawing = None, [], False

    def deactivate(self) -> None:
        self.timer.stop()
        if self.view is not None:
            self.commit()
        super().deactivate()

    def commit(self) -> None:
        self.timer.stop()
        pno, strokes = self.pno, [s for s in self.strokes if len(s) >= 2]
        self.pno, self.strokes, self.drawing = None, [], False
        if self.view is None:
            return
        self.view.viewport().update()
        if pno is None or not strokes:
            return
        style = self.style
        self.add(self.label, lambda d: annots.add_ink(d, pno, strokes, style, self.author))

    def mouse_press(self, ev, pno, pt) -> bool:
        if super().mouse_press(ev, pno, pt):
            return True
        if ev.button() != Qt.MouseButton.LeftButton or pno is None:
            return False
        self.timer.stop()
        if self.pno is not None and self.pno != pno:
            self.commit()
        self.pno = pno
        self.strokes.append([pymupdf.Point(pt)])
        self.drawing = True
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if not self.drawing:
            return False
        d = clamp_to_page(self.view, self.pno, disp(self.view, self.pno, pdf_on_page(self.view, self.pno, ev)))
        p = geometry.to_pdf(self.view.page_geom(self.pno), d)
        if abs(p - self.strokes[-1][-1]) * self.view.zoom >= 1.5:
            self.strokes[-1].append(p)
            self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if not self.drawing:
            return False
        self.drawing = False
        if len(self.strokes[-1]) < 2:
            self.strokes.pop()
        if self.strokes:
            self.timer.start(self.JOIN_MS)
        else:
            self.pno = None
        return True

    def paint(self, painter, view) -> None:
        if self.pno is None:
            return
        pen = self.paint_pen(view)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        for s in self.strokes:
            if len(s) < 2:
                continue
            pts = [view.pdf_to_scene(self.pno, p) for p in s]
            path = QPainterPath(QPointF(pts[0].x, pts[0].y))
            for p in pts[1:]:
                path.lineTo(QPointF(p.x, p.y))
            painter.drawPath(path)


def make_tool(win, kind: str, **kw) -> AnnotTool:
    if kind in MarkupTool.LABELS:
        return MarkupTool(win, kind)
    if kind in TextBoxTool.LABELS:
        return TextBoxTool(win, kind)
    if kind in ShapeTool.LABELS:
        return ShapeTool(win, kind)
    if kind in PolyTool.LABELS:
        return PolyTool(win, kind)
    return {"note": NoteTool, "caret": CaretTool, "attach": AttachTool, "ink": InkTool,
            "stamp": StampTool}[kind](win, **kw)
