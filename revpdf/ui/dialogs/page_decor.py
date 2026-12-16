"""Shared base for page decoration dialogs: page range, color button, live preview of the current page."""
from __future__ import annotations

from typing import Callable

import pymupdf
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.ops.pages import parse_ranges
from revpdf.core.render import pixmap_to_qimage

PREVIEW_W, PREVIEW_H = 300, 380


class ColorButton(QToolButton):
    """Swatch button; color() returns a PyMuPDF (r, g, b) float tuple."""

    def __init__(self, rgb=(0, 0, 0), parent=None):
        super().__init__(parent)
        self.setIconSize(QSize(28, 14))
        self.clicked.connect(self._pick)
        self.on_change: Callable[[], None] | None = None
        self.set_color(rgb)

    def set_color(self, rgb) -> None:
        self._rgb = tuple(float(c) for c in rgb[:3])
        pm = QPixmap(28, 14)
        pm.fill(QColor.fromRgbF(*self._rgb))
        self.setIcon(QIcon(pm))
        if self.on_change:
            self.on_change()

    def color(self) -> tuple[float, float, float]:
        return self._rgb

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor.fromRgbF(*self._rgb), self, "Color")
        if c.isValid():
            self.set_color((c.redF(), c.greenF(), c.blueF()))


class FileField(QWidget):
    def __init__(self, filter_: str, parent=None):
        super().__init__(parent)
        self.filter = filter_
        self.edit = QLineEdit(self)
        b = QPushButton("Browse…", self)
        b.clicked.connect(self._browse)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.edit, 1)
        lay.addWidget(b)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose File", "", self.filter)
        if path:
            self.edit.setText(path)

    def path(self) -> str:
        return self.edit.text().strip()


IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff);;All files (*)"


class DecorDialog(QDialog):
    """Subclasses fill self.form and implement apply(doc, pnos, preview_of=None)."""

    title = "Decorate"

    def __init__(self, parent, tab):
        super().__init__(parent)
        self.setWindowTitle(self.title)
        self.tab = tab
        self.count = tab.session.doc.page_count
        self.current = tab.view.current_page
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.update_preview)
        outer = QHBoxLayout(self)
        left = QVBoxLayout()
        self.form = QFormLayout()
        left.addLayout(self.form)
        # page range
        box = QGroupBox("Pages", self)
        bl = QVBoxLayout(box)
        self.r_all = QRadioButton("&All pages", box)
        self.r_cur = QRadioButton(f"&Current page ({self.current + 1})", box)
        rrow = QHBoxLayout()
        self.r_range = QRadioButton("&Range:", box)
        self.range = QLineEdit(box)
        self.range.setPlaceholderText(f"e.g. 1-3, 5, 8-{self.count}")
        rrow.addWidget(self.r_range)
        rrow.addWidget(self.range, 1)
        grp = QButtonGroup(self)
        for b in (self.r_all, self.r_cur, self.r_range):
            grp.addButton(b)
            b.toggled.connect(self.changed)
        self.range.textEdited.connect(lambda _t: (self.r_range.setChecked(True), self.changed()))
        self.r_all.setChecked(True)
        bl.addWidget(self.r_all)
        bl.addWidget(self.r_cur)
        bl.addLayout(rrow)
        left.addWidget(box)
        self.error = QLabel(self)
        self.error.setStyleSheet("color: #b00020")
        self.error.setWordWrap(True)
        left.addWidget(self.error)
        left.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        left.addWidget(self.buttons)
        outer.addLayout(left, 1)
        self.preview = QLabel(self)
        self.preview.setFixedSize(PREVIEW_W, PREVIEW_H)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #525659")
        outer.addWidget(self.preview)

    def finish_init(self) -> None:
        """Call at the end of the subclass constructor."""
        self.update_preview()

    def changed(self, *_a) -> None:
        self._timer.start()

    def pages(self) -> list[int]:
        if self.r_cur.isChecked():
            return [self.current]
        if self.r_range.isChecked():
            return parse_ranges(self.range.text(), self.count)
        return list(range(self.count))

    # subclass API --------------------------------------------------------------
    def validate(self) -> str | None:
        """Error message for invalid input, or None."""
        return None

    def apply(self, doc, pnos: list[int], preview_of: int | None = None):
        """Run the op on doc. preview_of = real page number when doc is a one-page preview copy."""
        raise NotImplementedError

    # ---------------------------------------------------------------------------
    def command(self):
        """fn(doc) -> ChangeSet for session.execute (raises ValueError on bad input)."""
        err = self.validate()
        if err:
            raise ValueError(err)
        pnos = self.pages()
        if not pnos:
            raise ValueError("No pages selected")
        return lambda doc: self.apply(doc, pnos)

    def _accept(self) -> None:
        try:
            self.command()
        except ValueError as e:
            self.error.setText(str(e) or "Invalid page range")
            return
        self.accept()

    def preview_image(self) -> QImage | None:
        src = self.tab.session.doc
        p = self.current
        tmp = pymupdf.open()
        try:
            tmp.insert_pdf(src, from_page=p, to_page=p)
            err = self.validate()
            try:
                in_range = p in self.pages()
            except ValueError:
                in_range = False
            if not err and in_range:
                self.apply(tmp, [0], preview_of=p)
            page = tmp[0]
            s = min(PREVIEW_W / page.rect.width, PREVIEW_H / page.rect.height)
            return pixmap_to_qimage(page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False))
        finally:
            tmp.close()

    def update_preview(self) -> None:
        try:
            self.error.setText(self.validate() or "")
            img = self.preview_image()
        except Exception as e:  # invalid image file, unreadable font, ...
            self.error.setText(str(e))
            return
        if img is not None:
            self.preview.setPixmap(QPixmap.fromImage(img))


def run_dialog(win, cls, label: str) -> None:
    """Show a DecorDialog for the current tab and run its command (UI entry point)."""
    tab = win.current_tab()
    if tab is None:
        return
    dlg = cls(win, tab)
    if dlg.exec() == QDialog.DialogCode.Accepted:
        win.run_command(label, dlg.command())
