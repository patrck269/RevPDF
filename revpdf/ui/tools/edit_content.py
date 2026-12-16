"""Edit Text & Images tool: in-place rich text editing, add text, select/move/resize/rotate images."""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

import pymupdf
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QImageReader, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFontComboBox,
    QFrame,
    QGraphicsProxyWidget,
    QHBoxLayout,
    QMenu,
    QMessageBox,
    QTextEdit,
    QToolButton,
)

from revpdf.core import geometry
from revpdf.core.fonts import resolve
from revpdf.core.ops import images as image_ops
from revpdf.core.ops.text import Para, Run, TextBlock, insert_block, read_blocks, replace_block
from revpdf.ui import icons
from revpdf.ui.tools.base import Tool
from revpdf.ui.viewer.view import qrect

HANDLE_PX = 4.0   # half handle size, viewport px
RING_PX = 7.0     # move-frame width around an edited block, viewport px
DRAG_PX = 3       # movement before a press becomes a drag
DEFAULT_FAMILY = "Arial"
DEFAULT_SIZE = 12.0
MIN_TEXT_W = 24.0

_ALIGN_FLAGS = {
    "left": Qt.AlignmentFlag.AlignLeft,
    "center": Qt.AlignmentFlag.AlignHCenter,
    "right": Qt.AlignmentFlag.AlignRight,
    "justify": Qt.AlignmentFlag.AlignJustify,
}


# ---------------------------------------------------------------------------- text frame geometry
def frame_origin(rect: pymupdf.Rect, rot: int) -> pymupdf.Point:
    """Corner of rect (unrotated space) where text with insert_htmlbox rotation `rot` starts."""
    return {0: rect.tl, 90: rect.bl, 180: rect.br, 270: rect.tr}[rot]


def frame_size(rect: pymupdf.Rect, rot: int) -> tuple[float, float]:
    return (rect.width, rect.height) if rot in (0, 180) else (rect.height, rect.width)


def frame_rect(origin: pymupdf.Point, w: float, h: float, rot: int) -> pymupdf.Rect:
    x, y = origin.x, origin.y
    if rot == 0:
        return pymupdf.Rect(x, y, x + w, y + h)
    if rot == 90:
        return pymupdf.Rect(x, y - w, x + h, y)
    if rot == 180:
        return pymupdf.Rect(x - w, y - h, x, y)
    return pymupdf.Rect(x - h, y, x, y + w)


def _flag(value, flag) -> bool:
    return bool(int(getattr(value, "value", value)) & int(flag.value))


# ---------------------------------------------------------------------------- inline editor
class BlockEditor(QTextEdit):
    """QTextEdit whose pixels are PDF points (scene units); fonts are sized so 1 pt = 1 px."""

    def __init__(self, tool: "EditContentTool", width_pt: float, min_height_pt: float,
                 auto_width_max: float | None = None):
        """auto_width_max: point text that grows to the right up to this width, then wraps."""
        super().__init__()
        self.tool = tool
        self.k = 72.0 / max(self.logicalDpiY(), 1)
        self._min_w = width_pt
        self._max_w = auto_width_max
        self._min_h = min_height_pt
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap if auto_width_max else QTextEdit.LineWrapMode.WidgetWidth)
        self.setAcceptRichText(False)
        self.setContentsMargins(0, 0, 0, 0)
        self.setViewportMargins(0, 0, 0, 0)
        self.document().setDocumentMargin(0)
        self.setStyleSheet("QTextEdit { background: white; color: black; border: none; }")
        self.setFixedWidth(max(int(math.ceil(width_pt)) + 1, 8))
        self.setFixedHeight(max(int(math.ceil(min_height_pt)), 8))
        self.document().contentsChanged.connect(self._fit)

    # formats ---------------------------------------------------------------
    def run_format(self, r: Run) -> QTextCharFormat:
        flags = (pymupdf.TEXT_FONT_BOLD if r.bold else 0) | (pymupdf.TEXT_FONT_ITALIC if r.italic else 0)
        f = QTextCharFormat()
        f.setFontFamilies([resolve(r.family, flags).qt_family])
        f.setFontPointSize(r.size * self.k)
        f.setFontHintingPreference(QFont.HintingPreference.PreferNoHinting)
        f.setFontWeight(QFont.Weight.Bold if r.bold else QFont.Weight.Normal)
        f.setFontItalic(r.italic)
        f.setFontUnderline(r.underline)
        c = r.color & 0xFFFFFF
        f.setForeground(QColor((c >> 16) & 255, (c >> 8) & 255, c & 255))
        return f

    def load(self, paras: list[Para], default: Run) -> None:
        doc = self.document()
        doc.setUndoRedoEnabled(False)
        cur = QTextCursor(doc)
        for i, p in enumerate(paras):
            if i:
                cur.insertBlock()
            bf = QTextBlockFormat()
            bf.setAlignment(_ALIGN_FLAGS[p.align])
            cur.setBlockFormat(bf)
            for r in p.runs:
                cur.insertText(r.text.replace("\n", "\u2028"), self.run_format(r))
        if not paras:
            fmt = self.run_format(default)
            cur.setCharFormat(fmt)
            self.setCurrentCharFormat(fmt)
        self.document().setDefaultFont(self.run_format(paras[0].runs[0] if paras and paras[0].runs else default).font())
        doc.setUndoRedoEnabled(True)
        doc.setModified(False)
        self._fit()

    def _run(self, text: str, fmt: QTextCharFormat) -> Run:
        fams = fmt.fontFamilies()
        family = fams[0] if fams else fmt.font().family()
        ps = fmt.fontPointSize() or fmt.font().pointSizeF()
        brush = fmt.foreground()
        col = brush.color() if brush.style() != Qt.BrushStyle.NoBrush else QColor(0, 0, 0)
        return Run(
            text=text.replace("\u2028", "\n").replace("\xa0", " "),
            family=family,
            size=round(ps / self.k, 2),
            color=(col.red() << 16) | (col.green() << 8) | col.blue(),
            bold=fmt.fontWeight() >= 600,
            italic=fmt.fontItalic(),
            underline=fmt.fontUnderline(),
        )

    def paras(self, original: list[Para]) -> list[Para]:
        """Rebuild paragraphs by walking the document's blocks and fragments."""
        out: list[Para] = []
        block = self.document().begin()
        i = 0
        while block.isValid():
            runs: list[Run] = []
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and frag.text():
                    r = self._run(frag.text(), frag.charFormat())
                    if runs and (runs[-1].family, runs[-1].size, runs[-1].color, runs[-1].bold, runs[-1].italic,
                                 runs[-1].underline) == (r.family, r.size, r.color, r.bold, r.italic, r.underline):
                        runs[-1].text += r.text
                    else:
                        runs.append(r)
                it += 1
            al = block.blockFormat().alignment()
            align = ("center" if _flag(al, Qt.AlignmentFlag.AlignHCenter) else
                     "right" if _flag(al, Qt.AlignmentFlag.AlignRight) else
                     "justify" if _flag(al, Qt.AlignmentFlag.AlignJustify) else "left")
            out.append(Para(runs, align, original[i].line_height if i < len(original) else None))
            block = block.next()
            i += 1
        while out and not any(r.text for r in out[-1].runs):
            out.pop()
        return out

    def has_text(self) -> bool:
        return bool(self.toPlainText().strip())

    def text_width(self) -> float:
        """Width of the text frame in points to commit."""
        if self._max_w is None:
            return self._min_w
        # small slack: Qt's layout and MuPDF's metrics differ slightly
        return max(self._min_w, min(self._max_w, (float(self.width()) - 1) * 1.02))

    # behaviour -------------------------------------------------------------
    def _fit(self) -> None:
        if self._max_w is not None and self.lineWrapMode() == QTextEdit.LineWrapMode.NoWrap:
            w = max(self._min_w, self.document().idealWidth() + 2)
            if w > self._max_w:
                w = self._max_w
                self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
            self.setFixedWidth(max(int(math.ceil(w)) + 1, 8))
        h = self.document().size().height()
        self.setFixedHeight(max(int(math.ceil(self._min_h)), int(math.ceil(h)) + 1))

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride:
            mods = ev.modifiers()
            plain = not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            editing = ev.key() in (Qt.Key.Key_B, Qt.Key.Key_I, Qt.Key.Key_U, Qt.Key.Key_Z, Qt.Key.Key_Y,
                                   Qt.Key.Key_C, Qt.Key.Key_V, Qt.Key.Key_X, Qt.Key.Key_A, Qt.Key.Key_Left,
                                   Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Return,
                                   Qt.Key.Key_Enter, Qt.Key.Key_Backspace, Qt.Key.Key_Delete)
            if plain or editing:
                ev.accept()
                return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        k, mods = ev.key(), ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if k == Qt.Key.Key_Escape:
            QTimer.singleShot(0, self.tool.cancel_editor)
            return
        if ctrl and k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QTimer.singleShot(0, self.tool.commit_editor)
            return
        if ctrl and k in (Qt.Key.Key_B, Qt.Key.Key_I, Qt.Key.Key_U):
            fmt = QTextCharFormat()
            cur = self.currentCharFormat()
            if k == Qt.Key.Key_B:
                fmt.setFontWeight(QFont.Weight.Normal if cur.fontWeight() >= 600 else QFont.Weight.Bold)
            elif k == Qt.Key.Key_I:
                fmt.setFontItalic(not cur.fontItalic())
            else:
                fmt.setFontUnderline(not cur.fontUnderline())
            self.mergeCurrentCharFormat(fmt)
            return
        super().keyPressEvent(ev)


class FormatBar(QFrame):
    """Floating format controls for the active BlockEditor (child of the view's viewport)."""

    def __init__(self, tool: "EditContentTool", editor: BlockEditor, parent):
        super().__init__(parent)
        self.tool = tool
        self.editor = editor
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(2)
        self.family = QFontComboBox(self)
        self.family.setMaximumWidth(170)
        self.family.currentFontChanged.connect(self._family)
        lay.addWidget(self.family)
        self.size = QDoubleSpinBox(self)
        self.size.setRange(1, 400)
        self.size.setDecimals(1)
        self.size.setSuffix(" pt")
        self.size.setKeyboardTracking(False)
        self.size.valueChanged.connect(self._size)
        lay.addWidget(self.size)
        self.bold = self._button("bold", "Bold (Ctrl+B)", True, lambda on: self._merge(weight=on))
        self.italic = self._button("italic", "Italic (Ctrl+I)", True, lambda on: self._merge(italic=on))
        self.underline = self._button("underline", "Underline (Ctrl+U)", True, lambda on: self._merge(underline=on))
        for b in (self.bold, self.italic, self.underline):
            lay.addWidget(b)
        self.color = self._button("palette", "Text color", False, lambda _on: self._pick_color())
        lay.addWidget(self.color)
        self.aligns = QButtonGroup(self)
        self.aligns.setExclusive(True)
        self.align_buttons = {}
        for name in ("left", "center", "right", "justify"):
            b = self._button(f"align-{name}", f"Align {name}", True, lambda on, n=name: on and self._align(n))
            self.aligns.addButton(b)
            self.align_buttons[name] = b
            lay.addWidget(b)
        lay.addWidget(self._button("check", "Apply (Ctrl+Enter)", False, lambda _on: QTimer.singleShot(0, tool.commit_editor)))
        lay.addWidget(self._button("x", "Cancel (Esc)", False, lambda _on: QTimer.singleShot(0, tool.cancel_editor)))
        self._sync_guard = False
        editor.currentCharFormatChanged.connect(lambda _f: self.sync())
        editor.cursorPositionChanged.connect(self.sync)
        self.sync()
        self.adjustSize()

    def _button(self, icon_name, tip, checkable, fn) -> QToolButton:
        b = QToolButton(self)
        b.setIcon(icons.icon(icon_name))
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        (b.toggled if checkable else b.clicked).connect(lambda v=False: None if self._sync_guard else fn(v))
        return b

    def sync(self) -> None:
        self._sync_guard = True
        try:
            fmt = self.editor.currentCharFormat()
            fams = fmt.fontFamilies()
            self.family.blockSignals(True)
            self.family.setCurrentFont(QFont(fams[0] if fams else DEFAULT_FAMILY))
            self.family.blockSignals(False)
            self.size.blockSignals(True)
            self.size.setValue((fmt.fontPointSize() or DEFAULT_SIZE * self.editor.k) / self.editor.k)
            self.size.blockSignals(False)
            self.bold.setChecked(fmt.fontWeight() >= 600)
            self.italic.setChecked(fmt.fontItalic())
            self.underline.setChecked(fmt.fontUnderline())
            al = self.editor.alignment()
            name = ("center" if _flag(al, Qt.AlignmentFlag.AlignHCenter) else
                    "right" if _flag(al, Qt.AlignmentFlag.AlignRight) else
                    "justify" if _flag(al, Qt.AlignmentFlag.AlignJustify) else "left")
            self.align_buttons[name].setChecked(True)
        finally:
            self._sync_guard = False

    def _merge(self, *, weight=None, italic=None, underline=None, family=None, size=None, color=None) -> None:
        fmt = QTextCharFormat()
        if weight is not None:
            fmt.setFontWeight(QFont.Weight.Bold if weight else QFont.Weight.Normal)
        if italic is not None:
            fmt.setFontItalic(italic)
        if underline is not None:
            fmt.setFontUnderline(underline)
        if family is not None:
            fmt.setFontFamilies([family])
        if size is not None:
            fmt.setFontPointSize(size * self.editor.k)
        if color is not None:
            fmt.setForeground(color)
        self.editor.mergeCurrentCharFormat(fmt)
        self.tool.focus_editor()

    def _family(self, font: QFont) -> None:
        if not self._sync_guard:
            self._merge(family=font.family())

    def _size(self, v: float) -> None:
        if not self._sync_guard:
            self._merge(size=v)

    def _pick_color(self) -> None:
        fmt = self.editor.currentCharFormat()
        start = fmt.foreground().color() if fmt.foreground().style() != Qt.BrushStyle.NoBrush else QColor(0, 0, 0)
        c = QColorDialog.getColor(start, self, "Text Color")
        if c.isValid():
            self._merge(color=c)

    def _align(self, name: str) -> None:
        self.editor.setAlignment(_ALIGN_FLAGS[name])
        self.tool.focus_editor()


# ---------------------------------------------------------------------------- tool
@dataclass
class _Edit:
    pno: int
    block: TextBlock
    rot: int
    is_new: bool
    widget: BlockEditor
    proxy: QGraphicsProxyWidget
    bar: FormatBar | None


def image_natural_size(path: str) -> tuple[float, float]:
    sz = QImageReader(path).size()
    if not sz.isValid() or sz.isEmpty():
        return (144.0, 144.0)
    return (sz.width() * 72.0 / 96.0, sz.height() * 72.0 / 96.0)


class EditContentTool(Tool):
    """Click a text block to edit it; drag a block or image to move it; Del deletes the selection."""

    name = "edit_content"
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, win=None, add: str | None = None, image_path: str | None = None):
        super().__init__(win)
        self.add = add  # None | "text" | "image"
        self.image_path = image_path
        if add == "text":
            self.name = "add_text"
            self.cursor = Qt.CursorShape.CrossCursor
        elif add == "image":
            self.cursor = Qt.CursorShape.CrossCursor
        self._cache: dict[int, tuple[int, list[TextBlock], list[image_ops.ImageInfo]]] = {}
        self.sel: tuple[str, int, object] | None = None  # ("text"|"image", pno, TextBlock|ImageInfo)
        self.drag: dict | None = None
        self.edit: _Edit | None = None
        self._busy = False
        self._deactivating = False

    # lifecycle -------------------------------------------------------------
    def activate(self, view) -> None:
        super().activate(view)
        view.session.changed.connect(self._on_changed)
        view.verticalScrollBar().valueChanged.connect(self._place_bar)
        view.horizontalScrollBar().valueChanged.connect(self._place_bar)
        view.zoom_changed.connect(self._place_bar)

    def deactivate(self) -> None:
        v = self.view
        if v is not None:
            self._deactivating = True
            try:
                self.commit_editor()
            finally:
                self._deactivating = False
            for sig, slot in ((v.session.changed, self._on_changed), (v.verticalScrollBar().valueChanged, self._place_bar),
                              (v.horizontalScrollBar().valueChanged, self._place_bar), (v.zoom_changed, self._place_bar)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self.sel = None
        self.drag = None
        super().deactivate()
        self._selection_changed()

    def _on_changed(self, _cs) -> None:
        if self._busy:
            return
        if self.edit is not None:
            self._close_editor()
        self.sel = None
        self.drag = None
        self._selection_changed()

    # content ---------------------------------------------------------------
    def content(self, pno: int) -> tuple[list[TextBlock], list[image_ops.ImageInfo]]:
        rev = self.view.page_revision(pno)
        hit = self._cache.get(pno)
        if hit and hit[0] == rev:
            return hit[1], hit[2]
        page = self.view.doc[pno]
        blocks, imgs = read_blocks(page, pno), image_ops.list_images(page)
        self._cache[pno] = (rev, blocks, imgs)
        return blocks, imgs

    def _hit(self, pno, pt) -> tuple[str, object] | None:
        if pno is None or pt is None:
            return None
        blocks, imgs = self.content(pno)
        p = pymupdf.Point(pt)
        for b in blocks:
            if p in b.rect:
                return "text", b
        for im in reversed(imgs):
            if p in im.rect:
                return "image", im
        return None

    def _geom(self, pno: int):
        return self.view.page_geom(pno)

    def _disp(self, pno: int, rect: pymupdf.Rect) -> pymupdf.Rect:
        return geometry.to_display(self._geom(pno), pymupdf.Rect(rect))

    def _disp_pt(self, ev, pno: int) -> pymupdf.Point:
        sp = self.view.mapToScene(ev.position().toPoint())
        pos = self.view.items_[pno].pos()
        return pymupdf.Point(sp.x() - pos.x(), sp.y() - pos.y())

    def _px(self) -> float:
        """One viewport pixel in display points."""
        return 1.0 / max(self.view.zoom, 1e-6)

    def selected_image(self) -> tuple[int, image_ops.ImageInfo] | None:
        if self.sel and self.sel[0] == "image":
            return self.sel[1], self.sel[2]  # type: ignore[return-value]
        return None

    def _select(self, sel) -> None:
        self.sel = sel
        self._selection_changed()
        if self.view is not None:
            self.view.viewport().update()

    def _selection_changed(self) -> None:
        if self.win is not None:
            self.win.refresh_actions()

    # handles -----------------------------------------------------------------
    def _sel_disp(self) -> pymupdf.Rect | None:
        if self.sel is None:
            return None
        if self.edit is not None and self.sel[0] == "text":
            e = self.edit
            w, h = e.widget.width(), e.widget.height()
            return self._disp(e.pno, frame_rect(frame_origin(e.block.rect, e.rot), w, h, e.rot))
        return self._disp(self.sel[1], self.sel[2].rect)

    def _handle_names(self) -> list[str]:
        if self.sel is None:
            return []
        if self.sel[0] == "image":
            return ["tl", "t", "tr", "r", "br", "b", "bl", "l"]
        blk: TextBlock = self.edit.block if self.edit is not None else self.sel[2]
        rot = self._text_rot(self.sel[1], blk)
        screen = (rot - self._geom(self.sel[1]).rotation) % 360
        return ["l", "r"] if screen in (0, 180) else ["t", "b"]

    @staticmethod
    def _handle_pos(r: pymupdf.Rect, name: str) -> pymupdf.Point:
        x = r.x0 if "l" in name else r.x1 if "r" in name else (r.x0 + r.x1) / 2
        y = r.y0 if "t" in name else r.y1 if "b" in name else (r.y0 + r.y1) / 2
        return pymupdf.Point(x, y)

    def _hit_handle(self, dp: pymupdf.Point) -> str | None:
        r = self._sel_disp()
        if r is None:
            return None
        tol = (HANDLE_PX + 2) * self._px()
        for name in self._handle_names():
            hp = self._handle_pos(r, name)
            if abs(hp.x - dp.x) <= tol and abs(hp.y - dp.y) <= tol:
                return name
        return None

    def _in_frame(self, dp: pymupdf.Point) -> bool:
        r = self._sel_disp()
        if r is None:
            return False
        ring = RING_PX * self._px()
        outer = r + (-ring, -ring, ring, ring)
        if self.edit is not None:
            return dp in outer and dp not in r
        return dp in outer

    def _text_rot(self, pno: int, blk: TextBlock) -> int:
        return self._geom(pno).rotation if blk.rotate is None else blk.rotate

    # mouse -------------------------------------------------------------------
    def mouse_press(self, ev, pno, pt) -> bool:
        if ev.button() == Qt.MouseButton.RightButton:
            return False
        if ev.button() != Qt.MouseButton.LeftButton:
            return False
        if self.sel is not None and self.add is None:
            spno = self.sel[1]
            dp = self._disp_pt(ev, spno)
            h = self._hit_handle(dp)
            if h is not None:
                self.drag = {"kind": "resize", "pno": spno, "handle": h, "start": dp, "orig": self._sel_disp(),
                             "cur": self._sel_disp(), "moved": False}
                return True
            if self.edit is not None and self._in_frame(dp):
                self.drag = {"kind": "move", "pno": spno, "start": dp, "orig": self._sel_disp(),
                             "cur": self._sel_disp(), "moved": False, "click_edit": False}
                return True
        if self.edit is not None:
            self.commit_editor()
            if self.view is None:
                return True
        if pno is None:
            self._select(None)
            return True
        dp = self._disp_pt(ev, pno)
        if self.add in ("text", "image"):
            self.drag = {"kind": "new", "pno": pno, "start": dp, "cur": pymupdf.Rect(dp, dp), "moved": False}
            return True
        hit = self._hit(pno, pt)
        if hit is None:
            self._select(None)
            return True
        self._select((hit[0], pno, hit[1]))
        orig = self._disp(pno, hit[1].rect)
        self.drag = {"kind": "move", "pno": pno, "start": dp, "orig": orig, "cur": orig, "moved": False,
                     "click_edit": hit[0] == "text", "click_view": ev.position()}
        return True

    def mouse_move(self, ev, pno, pt) -> bool:
        d = self.drag
        if d is None:
            self._hover(ev, pno, pt)
            return False
        if not ev.buttons() & Qt.MouseButton.LeftButton:
            return False
        dp = self._disp_pt(ev, d["pno"])
        delta = dp - d["start"]
        if not d["moved"] and max(abs(delta.x), abs(delta.y)) / self._px() < DRAG_PX:
            return True
        d["moved"] = True
        if d["kind"] == "move":
            d["cur"] = d["orig"] + (delta.x, delta.y, delta.x, delta.y)
        elif d["kind"] == "resize":
            d["cur"] = self._resized(d["orig"], d["handle"], delta, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        else:
            d["cur"] = self._new_rect(d["start"], dp)
        self.view.viewport().update()
        return True

    def _hover(self, ev, pno, pt) -> None:
        cur = self.cursor
        if self.add is None:
            if self.sel is not None:
                dp = self._disp_pt(ev, self.sel[1])
                h = self._hit_handle(dp)
                if h is not None:
                    cur = {"l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
                           "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
                           "tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor}.get(
                        h, Qt.CursorShape.SizeBDiagCursor)
                elif self.edit is not None and self._in_frame(dp):
                    cur = Qt.CursorShape.SizeAllCursor
            if cur == self.cursor:
                hit = self._hit(pno, pt)
                if hit is not None:
                    cur = Qt.CursorShape.IBeamCursor if hit[0] == "text" else Qt.CursorShape.SizeAllCursor
        self.view.viewport().setCursor(cur)

    def mouse_release(self, ev, pno, pt) -> bool:
        d = self.drag
        if d is None or ev.button() != Qt.MouseButton.LeftButton:
            return False
        self.drag = None
        self.view.viewport().update()
        kind = d["kind"]
        if kind == "new":
            self._finish_new(d)
            return True
        if not d["moved"]:
            if kind == "move" and d.get("click_edit") and self.sel and self.sel[0] == "text":
                self.open_editor(self.sel[1], self.sel[2], caret_view_pos=d.get("click_view"))
            return True
        new_pdf = geometry.to_pdf(self._geom(d["pno"]), d["cur"])
        if self.sel is None:
            return True
        kind_sel, spno, obj = self.sel
        if kind_sel == "text":
            self._apply_text_rect(spno, obj if self.edit is None else self.edit.block, new_pdf)
        else:
            img: image_ops.ImageInfo = obj  # type: ignore[assignment]
            self._run("Move Image", lambda doc: image_ops.transform_image(doc, spno, img.xref, img.rect, new_pdf,
                                                                          img.rotation),
                      reselect=("image", spno, new_pdf))
        return True

    def double_click(self, ev, pno, pt) -> bool:
        if self.add is not None or pno is None:
            return False
        hit = self._hit(pno, pt)
        if hit and hit[0] == "text" and self.edit is None:
            self._select(("text", pno, hit[1]))
            self.open_editor(pno, hit[1], caret_view_pos=ev.position())
            return True
        return hit is not None

    @staticmethod
    def _resized(r: pymupdf.Rect, h: str, delta: pymupdf.Point, keep_aspect: bool) -> pymupdf.Rect:
        x0, y0, x1, y1 = r.x0, r.y0, r.x1, r.y1
        if "l" in h:
            x0 = min(x0 + delta.x, x1 - 4)
        if "r" in h:
            x1 = max(x1 + delta.x, x0 + 4)
        if "t" in h:
            y0 = min(y0 + delta.y, y1 - 4)
        if "b" in h:
            y1 = max(y1 + delta.y, y0 + 4)
        out = pymupdf.Rect(x0, y0, x1, y1)
        if keep_aspect and len(h) == 2 and r.width > 0 and r.height > 0:
            s = max(out.width / r.width, out.height / r.height)
            w, hh = r.width * s, r.height * s
            ax = r.x1 if "l" in h else r.x0
            ay = r.y1 if "t" in h else r.y0
            out = pymupdf.Rect(ax - w if "l" in h else ax, ay - hh if "t" in h else ay,
                               ax if "l" in h else ax + w, ay if "t" in h else ay + hh)
        return out

    def _new_rect(self, a: pymupdf.Point, b: pymupdf.Point) -> pymupdf.Rect:
        r = pymupdf.Rect(a, b)
        r.normalize()
        if self.add == "image" and self.image_path:
            iw, ih = image_natural_size(self.image_path)
            w = max(r.width, 1.0)
            h = w * ih / iw
            r = pymupdf.Rect(a.x if b.x >= a.x else a.x - w, a.y if b.y >= a.y else a.y - h,
                             a.x + w if b.x >= a.x else a.x, a.y + h if b.y >= a.y else a.y)
        return r

    def _finish_new(self, d: dict) -> None:
        pno = d["pno"]
        g = self._geom(pno)
        if self.add == "image":
            path = self.image_path
            if not path:
                return
            if d["moved"] and d["cur"].width > 4:
                disp = d["cur"]
            else:
                iw, ih = image_natural_size(path)
                s = min(1.0, 0.8 * g.w / iw, 0.8 * g.h / ih)
                c = d["start"]
                disp = pymupdf.Rect(c.x - iw * s / 2, c.y - ih * s / 2, c.x + iw * s / 2, c.y + ih * s / 2)
            rect = geometry.to_pdf(g, disp)
            rot = g.rotation
            self.add = None
            self.image_path = None
            self.cursor = Qt.CursorShape.ArrowCursor
            self.view.viewport().setCursor(self.cursor)
            self._run("Add Image", lambda doc: image_ops.add_image(doc, pno, rect, path, rotate=rot),
                      reselect=("image", pno, rect))
            return
        # add text
        if d["moved"] and d["cur"].width >= MIN_TEXT_W and d["cur"].height >= 8:
            disp = d["cur"]
        else:
            s = d["start"]
            disp = pymupdf.Rect(s.x, s.y - DEFAULT_SIZE * 0.2, s.x + MIN_TEXT_W, s.y + DEFAULT_SIZE * 1.4)
        block = TextBlock(pno, geometry.to_pdf(g, disp), [], None)
        self.open_editor(pno, block, is_new=True, point=not (d["moved"] and disp is d["cur"]))

    def _room(self, pno: int, block: TextBlock, rot: int) -> float:
        """Distance from the text origin to the page edge along the text direction."""
        bounds = geometry.to_pdf(self._geom(pno), pymupdf.Rect(0, 0, self._geom(pno).w, self._geom(pno).h))
        o = frame_origin(block.rect, rot)
        return max(MIN_TEXT_W, {0: bounds.x1 - o.x, 90: o.y - bounds.y0, 180: o.x - bounds.x0,
                                270: bounds.y1 - o.y}[rot] - 4)

    @staticmethod
    def _is_point_text(block: TextBlock, rot: int) -> bool:
        """One line of text: edits grow it sideways instead of wrapping."""
        if len(block.paras) != 1 or not block.paras[0].runs:
            return False
        size = max(r.size for r in block.paras[0].runs)
        return frame_size(block.rect, rot)[1] < 1.8 * size

    # editor -------------------------------------------------------------------
    def open_editor(self, pno: int, block: TextBlock, *, is_new: bool = False, caret_view_pos=None,
                    point: bool | None = None) -> None:
        if self.edit is not None:
            self.commit_editor()
        v = self.view
        rot = self._text_rot(pno, block)
        w, h = frame_size(block.rect, rot)
        if point is None:
            point = self._is_point_text(block, rot)
        ed = BlockEditor(self, w, h, self._room(pno, block, rot) if point else None)
        default = Run("", DEFAULT_FAMILY, DEFAULT_SIZE, 0, False, False)
        ed.load(block.paras, default)
        proxy = QGraphicsProxyWidget()
        proxy.setWidget(ed)
        proxy.setZValue(10)
        v.scene().addItem(proxy)
        origin = v.pdf_to_scene(pno, frame_origin(block.rect, rot))
        proxy.setPos(origin.x, origin.y)
        proxy.setRotation((self._geom(pno).rotation - rot) % 360)
        bar = FormatBar(self, ed, v.viewport())
        self.edit = _Edit(pno, block, rot, is_new, ed, proxy, bar)
        self.sel = ("text", pno, block)
        bar.show()
        self._place_bar()
        self.focus_editor()
        if caret_view_pos is not None:
            p = proxy.mapFromScene(v.mapToScene(caret_view_pos.toPoint()))
            ed.setTextCursor(ed.cursorForPosition(p.toPoint()))
        ed.document().contentsChanged.connect(v.viewport().update)
        self._selection_changed()
        v.viewport().update()

    def focus_editor(self) -> None:
        if self.edit is not None and self.view is not None:
            self.view.setFocus()
            self.edit.proxy.setFocus()
            self.edit.widget.setFocus()

    def _place_bar(self, *_a) -> None:
        e = self.edit
        if e is None or e.bar is None or self.view is None:
            return
        v = self.view
        r = v.mapFromScene(e.proxy.sceneBoundingRect()).boundingRect()
        bar = e.bar
        bar.adjustSize()
        x = max(0, min(r.left(), v.viewport().width() - bar.width()))
        y = r.top() - bar.height() - 6
        if y < 0:
            y = min(r.bottom() + 6, v.viewport().height() - bar.height())
        bar.move(int(x), int(max(0, y)))
        bar.raise_()

    def _close_editor(self) -> _Edit | None:
        e = self.edit
        if e is None:
            return None
        self.edit = None
        if e.bar is not None:
            e.bar.hide()
            e.bar.deleteLater()
        e.widget.clearFocus()
        if e.proxy.scene() is not None:
            e.proxy.scene().removeItem(e.proxy)
        e.proxy.deleteLater()
        if self.view is not None:
            self.view.setFocus()
            self.view.viewport().update()
        return e

    def cancel_editor(self) -> None:
        e = self._close_editor()
        if e is not None and e.is_new:
            self.sel = None
        self._selection_changed()

    def commit_editor(self) -> None:
        e = self.edit
        if e is None:
            return
        paras = e.widget.paras(e.block.paras)
        modified = e.widget.document().isModified()
        has_text = e.widget.has_text()
        w0, h0 = frame_size(e.block.rect, e.rot)
        w = e.widget.text_width()
        h = max(h0, float(e.widget.height()))
        rect = frame_rect(frame_origin(e.block.rect, e.rot), w, h, e.rot)
        self._close_editor()
        pno = e.pno
        if e.is_new:
            self.sel = None
            if has_text:
                blk = TextBlock(pno, rect, paras, e.block.rotate)
                self._run("Add Text", lambda doc: insert_block(doc, blk), reselect=("text", pno, rect))
            if self.add == "text" and self.win is not None and self.view is not None and not self._deactivating:
                self.win.set_tool(EditContentTool(self.win))
            return
        if not modified:
            self._selection_changed()
            return
        blk = TextBlock(pno, rect, paras, e.block.rotate)
        old = e.block.rect
        self._run("Edit Text", lambda doc: replace_block(doc, old, blk), reselect=("text", pno, rect))

    def _apply_text_rect(self, pno: int, block: TextBlock, new_rect: pymupdf.Rect) -> None:
        paras = block.paras
        if self.edit is not None:
            paras = self.edit.widget.paras(self.edit.block.paras)
            if self.edit.is_new:
                e = self._close_editor()
                self.open_editor(pno, TextBlock(pno, new_rect, paras, e.block.rotate), is_new=True)
                return
            self._close_editor()
        blk = TextBlock(pno, new_rect, paras, block.rotate)
        old = block.rect
        self._run("Move Text", lambda doc: replace_block(doc, old, blk), reselect=("text", pno, new_rect))

    # commands -------------------------------------------------------------------
    def _run(self, label: str, fn, reselect: tuple | None = None) -> bool:
        if self.view is None:
            return False
        self._busy = True
        try:
            ok = self.run_command(label, fn)
        finally:
            self._busy = False
        self.sel = None
        if ok and reselect is not None and self.view is not None:
            kind, pno, rect = reselect
            self.sel = self._find(kind, pno, rect)
        self._selection_changed()
        if self.view is not None:
            self.view.viewport().update()
        return ok

    def _find(self, kind: str, pno: int, rect: pymupdf.Rect):
        if pno >= self.view.page_count():
            return None
        blocks, imgs = self.content(pno)
        best, area = None, 0.0
        for obj in (blocks if kind == "text" else imgs):
            inter = pymupdf.Rect(obj.rect) & pymupdf.Rect(rect)
            a = 0.0 if inter.is_empty else inter.width * inter.height
            if a > area:
                best, area = obj, a
        return (kind, pno, best) if best is not None else None

    def delete_selected(self) -> None:
        if self.sel is None:
            return
        kind, pno, obj = self.sel
        if self.edit is not None:
            self._close_editor()
        if kind == "text":
            old = obj.rect
            self._run("Delete Text", lambda doc: replace_block(doc, old, TextBlock(pno, old, [], obj.rotate)))
        else:
            r = obj.rect
            self._run("Delete Image", lambda doc: image_ops.remove_image(doc, pno, r))

    def rotate_selected_image(self, delta: int) -> None:
        """delta in degrees, positive = counter-clockwise on screen (PyMuPDF convention)."""
        hit = self.selected_image()
        if hit is None:
            return
        pno, img = hit
        c = (img.rect.tl + img.rect.br) / 2
        w, h = img.rect.width, img.rect.height
        new = pymupdf.Rect(c.x - h / 2, c.y - w / 2, c.x + h / 2, c.y + w / 2)
        rot = (img.rotation + delta) % 360
        self._run("Rotate Image", lambda doc: image_ops.transform_image(doc, pno, img.xref, img.rect, new, rot),
                  reselect=("image", pno, new))

    def replace_selected_image(self, path: str | None = None) -> None:
        hit = self.selected_image()
        if hit is None:
            return
        pno, img = hit
        if path is None:
            if not confirm(self.view, "Replace Image",
                           "The new picture replaces every use of this image in the document. Continue?"):
                return
            path = ask_image_file(self.view)
            if not path:
                return
        self._run("Replace Image", lambda doc: image_ops.replace_image(doc, pno, img.xref, path),
                  reselect=("image", pno, img.rect))

    def save_selected_image(self, path: str | None = None) -> None:
        hit = self.selected_image()
        if hit is None:
            return
        try:
            data, ext = image_ops.extract_image(self.view.doc, hit[1].xref)
        except Exception as e:
            if self.win is not None:
                self.win.warn(str(e))
            return
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self.view, "Save Image As", f"image.{ext}", f"Image (*.{ext})")
            if not path:
                return
        with open(path, "wb") as f:
            f.write(data)
        if self.win is not None:
            self.win.status(f"Saved {os.path.basename(path)}")

    # keys / menus / painting ---------------------------------------------------------
    def key_press(self, ev) -> bool:
        if ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.sel is not None and self.edit is None:
            self.delete_selected()
            return True
        if ev.key() == Qt.Key.Key_Escape:
            if self.add is not None and self.win is not None:
                self.win.set_tool(EditContentTool(self.win))
            else:
                self._select(None)
            return True
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.sel and self.sel[0] == "text" and self.edit is None:
            self.open_editor(self.sel[1], self.sel[2])
            return True
        return False

    def context_menu(self, pno, pt):
        if self.edit is not None:
            return None
        hit = self._hit(pno, pt)
        if hit is not None:
            self._select((hit[0], pno, hit[1]))
        if self.sel is None:
            return None
        menu = QMenu(self.view)

        def add(text, icon_name, fn):
            a = QAction(icons.icon(icon_name), text, menu)
            a.triggered.connect(lambda _c=False: fn())
            menu.addAction(a)

        if self.sel[0] == "text":
            add("Edit Text", "type", lambda: self.open_editor(self.sel[1], self.sel[2]))
        else:
            add("Replace Image…", "replace", self.replace_selected_image)
            add("Rotate 90° Clockwise", "rotate-cw", lambda: self.rotate_selected_image(-90))
            add("Rotate 90° Counterclockwise", "rotate-ccw", lambda: self.rotate_selected_image(90))
            add("Save Image As…", "image-down", self.save_selected_image)
        menu.addSeparator()
        add("Delete", "trash-2", self.delete_selected)
        return menu

    def paint(self, painter, view) -> None:
        vis = view.mapToScene(view.viewport().rect()).boundingRect()
        text_pen = view.outline_pen(QColor(0, 120, 215, 150), 1)
        text_pen.setStyle(Qt.PenStyle.DashLine)
        img_pen = view.outline_pen(QColor(230, 120, 0, 170), 1)
        img_pen.setStyle(Qt.PenStyle.DashLine)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.add is None:
            for it in view.items_:
                if not it.isVisible() or not it.sceneBoundingRect().intersects(vis):
                    continue
                blocks, imgs = self.content(it.pno)
                painter.setPen(text_pen)
                for b in blocks:
                    painter.drawRect(qrect(view.pdf_to_scene(it.pno, b.rect)))
                painter.setPen(img_pen)
                for im in imgs:
                    painter.drawRect(qrect(view.pdf_to_scene(it.pno, im.rect)))
        r = self._sel_disp()
        if r is not None and self.sel[1] < view.page_count():
            pos = view.items_[self.sel[1]].pos()
            sr = QRectF(r.x0 + pos.x(), r.y0 + pos.y(), r.width, r.height)
            px = self._px()
            if self.edit is not None:
                ring = RING_PX * px / 2
                sr = sr.adjusted(-ring, -ring, ring, ring)
            painter.setPen(view.outline_pen(QColor(0, 120, 215), 1.5))
            painter.drawRect(sr)
            hs = HANDLE_PX * px
            painter.setBrush(QColor(255, 255, 255))
            painter.setPen(view.outline_pen(QColor(0, 120, 215), 1))
            for name in self._handle_names():
                hp = self._handle_pos(r, name)
                painter.drawRect(QRectF(hp.x + pos.x() - hs, hp.y + pos.y() - hs, 2 * hs, 2 * hs))
        d = self.drag
        if d is not None and d["moved"]:
            pos = view.items_[d["pno"]].pos()
            c = d["cur"]
            pen = view.outline_pen(QColor(0, 120, 215), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(QColor(0, 120, 215, 30))
            painter.drawRect(QRectF(c.x0 + pos.x(), c.y0 + pos.y(), c.width, c.height))


# ---------------------------------------------------------------------------- prompts (never on test paths)
def confirm(parent, title: str, text: str) -> bool:
    return QMessageBox.question(parent, title, text) == QMessageBox.StandardButton.Yes


def ask_image_file(parent) -> str | None:
    path, _ = QFileDialog.getOpenFileName(parent, "Choose Image", "",
                                          "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff);;All files (*)")
    return path or None
