"""Fill & Sign tools: add text, check/cross/dot/line marks, place a saved signature."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QToolButton, QVBoxLayout, QWidget

from revpdf.core.ops import fillsign
from revpdf.ui import icons
from revpdf.ui.tools.base import Tool

MARK_SIZES = {"check": (14, 14), "cross": (14, 14), "dot": (14, 14), "line": (28, 14)}
MARK_LABELS = {"check": "Add Check Mark", "cross": "Add Cross Mark", "dot": "Add Dot", "line": "Add Line"}
SIGNATURE_WIDTH = 150.0
MIN_FONT, MAX_FONT, FONT_STEP = 6, 72, 2
OUTLINE = QColor(30, 90, 220)


def _page_rect(view, pno: int) -> QRectF:
    return view.items_[pno].sceneBoundingRect()


def _clamp(r: QRectF, bounds: QRectF) -> QRectF:
    dx = max(bounds.left() - r.left(), 0) + min(bounds.right() - r.right(), 0)
    dy = max(bounds.top() - r.top(), 0) + min(bounds.bottom() - r.bottom(), 0)
    return r.translated(dx, dy)


def _to_pdf_rect(view, pno: int, r: QRectF) -> pymupdf.Rect:
    return view.scene_to_pdf(pno, pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))


# ---------------------------------------------------------------------------------- text
class _TextBox(QFrame):
    """Inline editor: A-/A+ bar above a growing plain-text box."""

    def __init__(self, tool: "FillTextTool"):
        super().__init__()
        self.tool = tool
        self.setStyleSheet("QFrame { background: transparent; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QWidget()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(1)
        self.smaller = QToolButton()
        self.smaller.setIcon(icons.icon("a-arrow-down"))
        self.smaller.setToolTip("Smaller text")
        self.bigger = QToolButton()
        self.bigger.setIcon(icons.icon("a-arrow-up"))
        self.bigger.setToolTip("Larger text")
        for b in (self.smaller, self.bigger):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedSize(14, 14)
            b.setStyleSheet("QToolButton { background: white; border: 1px solid #1e5adc; padding: 0px; }")
            bl.addWidget(b)
        bl.addStretch(1)
        self.bar_h = 15
        bar.setFixedHeight(self.bar_h)
        lay.addWidget(bar)
        self.edit = QPlainTextEdit()
        self.edit.setFrameShape(QFrame.Shape.NoFrame)
        self.edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.edit.document().setDocumentMargin(0)
        self.edit.setStyleSheet("QPlainTextEdit { background: rgba(255,255,255,200); color: black;"
                                " border: 1px dashed #1e5adc; padding: 0px; }")
        lay.addWidget(self.edit)
        self.setMinimumSize(1, 1)
        self.edit.setMinimumSize(1, 1)
        self.smaller.clicked.connect(lambda: tool.change_size(-FONT_STEP))
        self.bigger.clicked.connect(lambda: tool.change_size(FONT_STEP))
        self.edit.textChanged.connect(tool.fit_editor)


class FillTextTool(Tool):
    """Click to type text; click away or Ctrl+Enter writes it to the page, Esc cancels."""

    name = "fs_text"
    cursor = Qt.CursorShape.IBeamCursor
    fontsize = 12.0  # shared by every instance: the last size used

    def __init__(self, win=None):
        super().__init__(win)
        self.box: _TextBox | None = None
        self.proxy = None
        self._pno: int | None = None
        self._anchor: QPointF | None = None  # scene top-left of the text
        self._session = None

    def deactivate(self) -> None:
        self.commit()
        super().deactivate()

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if self.box is not None:
            self.commit()
            return True
        if pno is None:
            return False
        self.open_editor(pno, self.view.mapToScene(ev.position().toPoint()))
        return True

    def open_editor(self, pno: int, scene_pt: QPointF) -> None:
        self._pno, self._anchor, self._session = pno, QPointF(scene_pt), self.view.session
        self.box = _TextBox(self)
        self.box.edit.installEventFilter(self._filter())
        self.proxy = self.view.scene().addWidget(self.box)
        self.proxy.setZValue(1000)
        self._apply_font()
        self.view.setFocus()
        self.view.scene().setFocusItem(self.proxy)
        self.box.edit.setFocus()

    def _filter(self) -> QObject:
        tool = self

        class F(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.Type.KeyPress:
                    if ev.key() == Qt.Key.Key_Escape:
                        tool.cancel()
                        return True
                    if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                            ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
                        tool.commit()
                        return True
                elif ev.type() == QEvent.Type.FocusOut and ev.reason() != Qt.FocusReason.PopupFocusReason:
                    box = tool.box
                    QTimer.singleShot(0, lambda: tool._focus_lost(box))
                return False

        self._filter_obj = F(self.box)
        return self._filter_obj

    def _focus_lost(self, box) -> None:
        if self.box is box and box is not None and not box.edit.hasFocus():
            self.commit()

    def _font(self) -> QFont:
        f = QFont("Arial")
        f.setPixelSize(max(1, round(self.fontsize)))  # scene units = points
        return f

    def _apply_font(self) -> None:
        if self.box is None:
            return
        self.box.edit.setFont(self._font())
        self.fit_editor()

    def change_size(self, delta: float) -> None:
        FillTextTool.fontsize = float(min(MAX_FONT, max(MIN_FONT, self.fontsize + delta)))
        self._apply_font()
        if self.box is not None:
            self.box.edit.setFocus()

    def fit_editor(self) -> None:
        if self.box is None or self.proxy is None:
            return
        fm = QFontMetricsF(self._font())
        lines = self.box.edit.toPlainText().split("\n") or [""]
        w = max(fm.horizontalAdvance(ln) for ln in lines) + fm.horizontalAdvance("MM")
        h = fm.lineSpacing() * len(lines) + 4
        bar = self.box.bar_h
        self.proxy.setGeometry(QRectF(self._anchor.x(), self._anchor.y() - bar, max(w, 40), h + bar))

    def text(self) -> str:
        return self.box.edit.toPlainText() if self.box is not None else ""

    def _close(self) -> None:
        if self.proxy is not None:
            scene = self.proxy.scene()
            if scene is not None:
                scene.removeItem(self.proxy)
            self.proxy.deleteLater()
        self.box = self.proxy = None

    def cancel(self) -> None:
        self._close()

    def commit(self) -> None:
        if self.box is None:
            return
        text = self.text()
        pno, anchor, session = self._pno, self._anchor, self._session
        view = self.view
        self._close()
        if not text.strip() or view is None or session.doc is None:
            return
        # the editor's first line starts 1 px (document frame) below its top edge
        pt = view.scene_to_pdf(pno, pymupdf.Point(anchor.x(), anchor.y() + 1))
        size = self.fontsize
        if self.win is not None:
            self.win.run_command("Add Text", lambda d: fillsign.place_text(d, pno, pt, text, size), session=session)
        else:
            session.execute("Add Text", lambda d: fillsign.place_text(d, pno, pt, text, size))


# ---------------------------------------------------------------------------------- marks
def mark_path(kind: str, r: QRectF) -> QPainterPath:
    """Preview of a mark in scene coordinates (same proportions as fillsign.place_mark)."""
    def P(fx, fy):
        return QPointF(r.left() + fx * r.width(), r.top() + fy * r.height())

    path = QPainterPath()
    if kind == "check":
        path.moveTo(P(0.1, 0.55))
        path.lineTo(P(0.4, 0.85))
        path.lineTo(P(0.9, 0.15))
    elif kind == "cross":
        path.moveTo(P(0.15, 0.15))
        path.lineTo(P(0.85, 0.85))
        path.moveTo(P(0.85, 0.15))
        path.lineTo(P(0.15, 0.85))
    elif kind == "dot":
        rad = min(r.width(), r.height()) * 0.25
        path.addEllipse(P(0.5, 0.5), rad, rad)
    else:
        path.moveTo(P(0.0, 0.5))
        path.lineTo(P(1.0, 0.5))
    return path


class MarkTool(Tool):
    """Click places a mark; it can be dragged until the next click (or Enter) writes it."""

    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None, kind: str = "check"):
        super().__init__(win)
        self.kind = kind
        self.name = f"fs_{kind}"
        self.pending: tuple[int, QRectF] | None = None  # (pno, scene rect)
        self._session = None
        self._drag: QPointF | None = None

    def deactivate(self) -> None:
        self.commit()
        super().deactivate()

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        sp = self.view.mapToScene(ev.position().toPoint())
        if self.pending is not None and self.pending[1].contains(sp):
            self._drag = sp
            return True
        self.commit()
        if pno is None:
            return False
        w, h = MARK_SIZES[self.kind]
        r = _clamp(QRectF(sp.x() - w / 2, sp.y() - h / 2, w, h), _page_rect(self.view, pno))
        self.pending, self._session, self._drag = (pno, r), self.view.session, sp
        self.view.viewport().update()
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        if self._drag is None or self.pending is None:
            return False
        sp = self.view.mapToScene(ev.position().toPoint())
        p, r = self.pending
        self.pending = (p, _clamp(r.translated(sp - self._drag), _page_rect(self.view, p)))
        self._drag = sp
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._drag is None:
            return False
        self._drag = None
        return True

    def key_press(self, ev) -> bool:
        if self.pending is None:
            return False
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.commit()
            return True
        if ev.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.pending = None
            self.view.viewport().update()
            return True
        return False

    def commit(self) -> None:
        if self.pending is None or self.view is None:
            self.pending = None
            return
        pno, r = self.pending
        self.pending = None
        session, view = self._session, self.view
        if session is None or session.doc is None or session is not view.session:
            return
        rect = _to_pdf_rect(view, pno, r)
        kind = self.kind
        label = MARK_LABELS[kind]
        if self.win is not None:
            self.win.run_command(label, lambda d: fillsign.place_mark(d, pno, rect, kind), session=session)
        else:
            session.execute(label, lambda d: fillsign.place_mark(d, pno, rect, kind))
        view.viewport().update()

    def paint(self, painter: QPainter, view) -> None:
        if self.pending is None:
            return
        _, r = self.pending
        painter.setPen(view.outline_pen(OUTLINE, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(r.adjusted(-1, -1, 1, 1))
        pen = QPen(QColor(0, 0, 0), fillsign.MARK_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QColor(0, 0, 0) if self.kind == "dot" else Qt.BrushStyle.NoBrush)
        painter.drawPath(mark_path(self.kind, r))


# ---------------------------------------------------------------------------------- sign
class SignTool(Tool):
    """Drag a rectangle (aspect locked to the signature) or click to place a signature."""

    name = "fs_sign"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, win=None, png_path: str | None = None):
        super().__init__(win)
        self.png_path = png_path
        self.png: bytes | None = None
        self.image: QImage | None = None
        self.aspect = 3.0
        if png_path:
            with open(png_path, "rb") as fh:
                self.png = fh.read()
            w, h = fillsign.png_size(self.png)
            self.aspect = w / max(h, 1)
        self._pno: int | None = None
        self._start: QPointF | None = None
        self._cur: QPointF | None = None
        self._hover: QPointF | None = None

    def _qimage(self) -> QImage | None:
        if self.image is None and self.png is not None:
            self.image = QImage.fromData(self.png)
        return self.image

    def _default_rect(self, sp: QPointF) -> QRectF:
        w = SIGNATURE_WIDTH
        h = w / self.aspect
        return QRectF(sp.x(), sp.y() - h / 2, w, h)

    def _rect(self) -> QRectF:
        a, b = self._start, self._cur
        dx, dy = b.x() - a.x(), b.y() - a.y()
        if abs(dx) * self.view.zoom < 4 and abs(dy) * self.view.zoom < 4:
            return _clamp(self._default_rect(a), _page_rect(self.view, self._pno))
        w = max(abs(dx), abs(dy) * self.aspect)
        h = w / self.aspect
        x = a.x() if dx >= 0 else a.x() - w
        y = a.y() if dy >= 0 else a.y() - h
        return QRectF(x, y, w, h)

    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() != Qt.MouseButton.LeftButton or pno is None or self.png is None:
            return False
        self._pno = pno
        self._start = self._cur = self.view.mapToScene(ev.position().toPoint())
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        sp = self.view.mapToScene(ev.position().toPoint())
        if self._start is None:
            self._hover = sp if pno is not None else None
            self.view.viewport().update()
            return False
        self._cur = sp
        self.view.viewport().update()
        return True

    def mouse_release(self, ev, pno, pt) -> bool:
        if self._start is None:
            return False
        r = self._rect()
        page = self._pno
        self._start = self._cur = None
        bounds = _page_rect(self.view, page)
        if not bounds.contains(r):
            r = r.intersected(bounds)
            if r.width() < 2 or r.height() < 2:
                return True
            # keep the signature's proportions inside the clipped area
            w = min(r.width(), r.height() * self.aspect)
            r = QRectF(r.left(), r.top(), w, w / self.aspect)
        rect = _to_pdf_rect(self.view, page, r)
        png = self.png
        self.run_command("Place Signature", lambda d: fillsign.place_signature(d, page, rect, png))
        return True

    def paint(self, painter: QPainter, view) -> None:
        if self._start is not None:
            r = self._rect()
        elif self._hover is not None:
            r = self._default_rect(self._hover)
        else:
            return
        img = self._qimage()
        painter.setOpacity(0.6)
        if img is not None and not img.isNull():
            painter.drawImage(r, img)
        painter.setOpacity(1.0)
        painter.setPen(view.outline_pen(OUTLINE, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(r)
