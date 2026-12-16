"""Form filling in the Hand tool: field highlight, inline editors, Tab traversal.

Installed as ``win.form_click_handler``. Every committed value is one ``set_value``
command (MuPDF JavaScript runs calculate/validate scripts); a rejected value is reported
in the status bar and the document stays unchanged.
"""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QWidget,
)

from revpdf.core.ops import forms, formjs
from revpdf.core.session import CommandError
from revpdf.settings import settings
from revpdf.ui.viewer.view import qrect

HIGHLIGHT = QColor(204, 215, 255, 130)
REQUIRED_PEN = QColor(220, 0, 0)
FILLABLE = ("text", "checkbox", "radio", "combo", "list", "button")
EDITOR_KINDS = ("text", "combo", "list")
RESTRICTED = "Filling forms is restricted by document security."


def cached_fields(view, pno: int) -> list[forms.FieldInfo]:
    """Fields of a page, cached on the view per page revision."""
    cache = view.__dict__.setdefault("_fields_cache", {})
    rev = view.page_revision(pno)
    hit = cache.get(pno)
    if hit and hit[0] == rev:
        return hit[1]
    doc = view.doc
    if doc.xref_get_key(doc.page_xref(pno), "Annots")[0] == "null":
        fields: list[forms.FieldInfo] = []
    else:
        fields = forms.page_fields(doc[pno], pno)
    cache[pno] = (rev, fields)
    return fields


def field_at(view, pno, pt) -> forms.FieldInfo | None:
    if pno is None or pt is None:
        return None
    p = pymupdf.Point(pt)
    for f in reversed(cached_fields(view, pno)):
        if p in f.rect:
            return f
    return None


def visible_pages(view) -> list[int]:
    vis = view.mapToScene(view.viewport().rect()).boundingRect()
    return [it.pno for it in view.items_ if it.isVisible() and it.sceneBoundingRect().intersects(vis)]


def field_scene_rect(view, f: forms.FieldInfo) -> QRectF:
    return qrect(view.pdf_to_scene(f.pno, f.rect))


def is_on(f: forms.FieldInfo) -> bool:
    return f.value not in (False, "Off", "", None)


def _editor_font(f: forms.FieldInfo, height: float, multiline: bool) -> QFont:
    size = f.fontsize or (12.0 if multiline else max(4.0, min(height * 0.65, 14.0)))
    font = QFont("Arial")
    font.setPixelSize(max(1, round(size)))  # scene units are points; the view scales them
    return font


class _FocusFrame(QWidget):
    """Transparent keyboard focus holder over a check box, radio button or push button."""

    def paintEvent(self, ev):
        p = QPainter(self)
        pen = QPen(QColor(0, 0, 0), 0, Qt.PenStyle.DotLine)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))


class _Editor:
    def __init__(self, view, f: forms.FieldInfo, widget: QWidget, original):
        self.view = view
        self.session = view.session
        self.field = f
        self.widget = widget
        self.original = original
        self.proxy = view.scene().addWidget(widget)
        self.proxy.setZValue(1000)
        self.proxy.setGeometry(field_scene_rect(view, f))

    @property
    def kind(self) -> str:
        return self.field.kind

    def value(self):
        w = self.widget
        if isinstance(w, QLineEdit):
            return w.text()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        if isinstance(w, QComboBox):
            return w.currentText()
        if isinstance(w, QListWidget):
            sel = [it.text() for it in w.selectedItems()]
            if self.field.flags & forms.MULTI_SELECT:
                return sel
            return sel[0] if sel else ""
        return self.original

    def dispose(self) -> None:
        self.widget.removeEventFilter(self.filter)
        scene = self.proxy.scene()
        if scene is not None:
            scene.removeItem(self.proxy)
        self.proxy.deleteLater()


class FormFiller(QObject):
    """Owns the field highlight, hover cursors and the one open field editor."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.highlight = settings.highlight_fields
        self.editor: _Editor | None = None
        win.form_click_handler = self.click
        win.hover_cursors.append(self.hover)
        win.overlay_painters.append(self.paint)
        win.tab_changed.connect(lambda _tab: self.commit())
        win.tool_changed.connect(lambda _tool: self.commit())

    # ------------------------------------------------------------------ hooks
    def set_highlight(self, on: bool) -> None:
        self.highlight = bool(on)
        settings.highlight_fields = self.highlight
        for tab in self.win.tabs_list():
            tab.view.viewport().update()

    def _fillable(self, view, f: forms.FieldInfo | None) -> bool:
        return f is not None and f.kind in FILLABLE and not f.flags & forms.READ_ONLY

    def hover(self, view, pno, pt):
        f = field_at(view, pno, pt)
        if not self._fillable(view, f) or not view.session.can(pymupdf.PDF_PERM_FORM):
            return None
        return Qt.CursorShape.IBeamCursor if f.kind == "text" else Qt.CursorShape.PointingHandCursor

    def paint(self, painter: QPainter, view) -> None:
        if not self.highlight or getattr(view.tool, "edits_forms", False):
            return
        painter.setBrush(HIGHLIGHT)
        for pno in visible_pages(view):
            for f in cached_fields(view, pno):
                if f.flags & forms.READ_ONLY:
                    continue
                r = field_scene_rect(view, f)
                painter.setPen(view.outline_pen(REQUIRED_PEN, 1.0) if f.flags & forms.REQUIRED else Qt.PenStyle.NoPen)
                painter.drawRect(r)

    def click(self, view, pno, pt, ev) -> bool:
        f = field_at(view, pno, pt)
        if not self._fillable(view, f):
            if self.editor is not None:
                self.commit()
            return False
        if not view.session.can(pymupdf.PDF_PERM_FORM):
            self.win.status(RESTRICTED)
            return False
        self.activate(view, f)
        return True

    # ------------------------------------------------------------------ actions
    def activate(self, view, f: forms.FieldInfo) -> None:
        """Open the editor for a field, or toggle/press it."""
        self.commit()
        if f.kind in EDITOR_KINDS:
            self.open_editor(view, f)
        elif f.kind == "checkbox":
            self.set_value(view, f, not is_on(f))
        elif f.kind == "radio":
            if not is_on(f):
                self.set_value(view, f, True)
        elif f.kind == "button":
            self.press(view, f)

    def set_value(self, view, f: forms.FieldInfo, value) -> bool:
        try:
            view.session.execute("Fill Form Field", lambda d: formjs.set_value(d, f.pno, f.xref, value))
        except CommandError as e:
            self.win.status(str(e), 5000)
            return False
        return True

    def press(self, view, f: forms.FieldInfo) -> None:
        if not settings.forms_js:
            self.win.status("Form JavaScript is turned off in Preferences.", 5000)
            return
        try:
            view.session.execute("Press Button", lambda d: formjs.press_button(d, f.pno, f.xref))
        except CommandError as e:
            self.win.status(str(e), 5000)

    # ------------------------------------------------------------------ editors
    def open_editor(self, view, f: forms.FieldInfo) -> None:
        self.commit()
        r = field_scene_rect(view, f)
        multiline = bool(f.flags & forms.MULTILINE)
        font = _editor_font(f, r.height(), multiline)
        style = "border: none; padding: 0px; margin: 0px; background: rgba(255, 255, 255, 240); color: black;"
        if f.kind == "text":
            if multiline:
                w = QPlainTextEdit()
                w.setPlainText(str(f.value))
                w.setFrameShape(QFrame.Shape.NoFrame)
                w.document().setDocumentMargin(1)
            else:
                w = QLineEdit(str(f.value))
                w.setFrame(False)
                w.setTextMargins(1, 0, 1, 0)
                if f.flags & forms.PASSWORD:
                    w.setEchoMode(QLineEdit.EchoMode.Password)
                if f.maxlen:
                    w.setMaxLength(f.maxlen)
                w.selectAll()
            original = str(f.value)
        elif f.kind == "combo":
            w = QComboBox()
            w.setEditable(bool(f.flags & forms.EDITABLE))
            w.addItems(f.options)
            cur = str(f.value[0] if isinstance(f.value, list) and f.value else f.value)
            if cur in f.options:
                w.setCurrentIndex(f.options.index(cur))
            elif w.isEditable():
                w.setEditText(cur)
            else:
                w.setCurrentIndex(-1)
            original = cur
        else:
            w = QListWidget()
            w.addItems(f.options)
            multi = bool(f.flags & forms.MULTI_SELECT)
            w.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection if multi
                               else QAbstractItemView.SelectionMode.SingleSelection)
            cur = f.value if isinstance(f.value, list) else ([f.value] if f.value else [])
            for i in range(w.count()):
                if w.item(i).text() in cur:
                    w.item(i).setSelected(True)
            original = [str(v) for v in cur] if multi else (str(cur[0]) if cur else "")
        w.setFont(font)
        w.setMinimumSize(1, 1)
        w.setStyleSheet(style if f.kind == "text" else "")
        ed = _Editor(view, f, w, original)
        ed.filter = _EditorFilter(self, ed)
        w.installEventFilter(ed.filter)
        self.editor = ed
        view.ensureVisible(ed.proxy.sceneBoundingRect(), 20, 20)
        view.setFocus()
        view.scene().setFocusItem(ed.proxy)
        w.setFocus()
        if isinstance(w, QComboBox):
            if w.isEditable():
                w.lineEdit().installEventFilter(ed.filter)
            w.activated.connect(lambda _i, ed=ed: self._commit_if(ed))
            if not w.isEditable():
                QTimer.singleShot(0, lambda ed=ed: self.editor is ed and ed.widget.showPopup())
        elif isinstance(w, QListWidget) and not f.flags & forms.MULTI_SELECT:
            w.itemClicked.connect(lambda _it, ed=ed: self._commit_if(ed))

    def open_focus(self, view, f: forms.FieldInfo) -> None:
        """Keyboard focus on a check box/radio/button: Space toggles or presses."""
        self.commit()
        w = _FocusFrame()
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        w.setStyleSheet("background: transparent;")
        w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        ed = _Editor(view, f, w, None)
        ed.filter = _EditorFilter(self, ed)
        w.installEventFilter(ed.filter)
        self.editor = ed
        view.ensureVisible(ed.proxy.sceneBoundingRect(), 20, 20)
        view.setFocus()
        view.scene().setFocusItem(ed.proxy)
        w.setFocus()

    def _commit_if(self, ed: _Editor, move: int = 0) -> None:
        if self.editor is ed:
            self.commit(move)

    def commit(self, move: int = 0) -> None:
        ed = self.editor
        if ed is None:
            return
        self.editor = None
        value = ed.value()
        ed.dispose()
        if ed.session.doc is None:
            return
        ok = True
        if ed.widget.__class__ is not _FocusFrame and value != ed.original:
            ok = self.set_value(ed.view, ed.field, value)
        if move and ok:
            self.advance(ed.view, ed.field, move)

    def cancel(self) -> None:
        ed = self.editor
        if ed is not None:
            self.editor = None
            ed.dispose()

    def toggle_focused(self) -> None:
        ed = self.editor
        if ed is None:
            return
        view, f = ed.view, ed.field
        self.cancel()
        self.activate(view, f)
        # keep keyboard focus on the same field after the command
        nf = next((x for x in cached_fields(view, f.pno) if x.xref == f.xref), None)
        if nf is not None and nf.kind != "text":
            self.open_focus(view, nf)

    def traversal(self, view) -> list[forms.FieldInfo]:
        out = []
        for pno in formjs.pages_with_annots(view.doc):
            out.extend(f for f in cached_fields(view, pno) if self._fillable(view, f))
        return out

    def advance(self, view, f: forms.FieldInfo, step: int) -> None:
        order = self.traversal(view)
        if not order:
            return
        idx = next((i for i, x in enumerate(order) if (x.pno, x.xref) == (f.pno, f.xref)), -1)
        nxt = order[(idx + step) % len(order)] if idx >= 0 else order[0]
        if nxt.kind in EDITOR_KINDS:
            self.open_editor(view, nxt)
        else:
            self.open_focus(view, nxt)


class _EditorFilter(QObject):
    def __init__(self, filler: FormFiller, ed: _Editor):
        super().__init__(ed.widget)
        self.filler = filler
        self.ed = ed

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        f = self.filler
        if t == QEvent.Type.KeyPress:
            k, mods = ev.key(), ev.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            if k == Qt.Key.Key_Escape:
                if f.editor is self.ed:
                    f.cancel()
                return True
            if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                back = k == Qt.Key.Key_Backtab or bool(mods & Qt.KeyboardModifier.ShiftModifier)
                f._commit_if(self.ed, -1 if back else 1)
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if isinstance(self.ed.widget, QPlainTextEdit) and not ctrl:
                    return False
                if isinstance(self.ed.widget, _FocusFrame):
                    if f.editor is self.ed:
                        f.toggle_focused()
                    return True
                f._commit_if(self.ed)
                return True
            if k == Qt.Key.Key_Space and isinstance(self.ed.widget, _FocusFrame):
                if f.editor is self.ed:
                    f.toggle_focused()
                return True
        elif t == QEvent.Type.FocusOut and ev.reason() != Qt.FocusReason.PopupFocusReason:
            ed = self.ed
            QTimer.singleShot(0, lambda: self._focus_lost(ed))
        return False

    def _focus_lost(self, ed: _Editor) -> None:
        f = self.filler
        if f.editor is not ed:
            return
        w = ed.widget
        if w.hasFocus() or (isinstance(w, QComboBox) and (w.view().isVisible() or
                                                           (w.lineEdit() is not None and w.lineEdit().hasFocus()))):
            return
        f.commit()
