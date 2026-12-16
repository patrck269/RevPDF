"""Bates numbering dialog."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QLineEdit, QSpinBox

from revpdf.core.ops import decorate
from revpdf.ui.dialogs.page_decor import ColorButton, DecorDialog

POSITIONS = [("Bottom right", "br"), ("Bottom center", "bc"), ("Bottom left", "bl"),
             ("Top right", "tr"), ("Top center", "tc"), ("Top left", "tl")]


class BatesDialog(DecorDialog):
    title = "Bates Numbering"

    def __init__(self, parent, tab):
        super().__init__(parent, tab)
        self.prefix = QLineEdit(self)
        self.suffix = QLineEdit(self)
        self.start = QSpinBox(self)
        self.start.setRange(0, 999_999_999)
        self.start.setValue(1)
        self.digits = QSpinBox(self)
        self.digits.setRange(1, 15)
        self.digits.setValue(6)
        self.position = QComboBox(self)
        for text, code in POSITIONS:
            self.position.addItem(text, code)
        self.size = QDoubleSpinBox(self)
        self.size.setRange(4, 72)
        self.size.setValue(9)
        self.size.setSuffix(" pt")
        self.color = ColorButton((0, 0, 0), self)
        self.color.on_change = self.changed
        self.sample = QLabel(self)
        for w, label in ((self.prefix, "Prefix:"), (self.start, "Start number:"), (self.digits, "Digits:"),
                         (self.suffix, "Suffix:"), (self.position, "Position:"), (self.size, "Font size:"),
                         (self.color, "Color:"), (self.sample, "Sample:")):
            self.form.addRow(label, w)
        self.prefix.textChanged.connect(self.changed)
        self.suffix.textChanged.connect(self.changed)
        self.start.valueChanged.connect(self.changed)
        self.digits.valueChanged.connect(self.changed)
        self.position.currentIndexChanged.connect(self.changed)
        self.size.valueChanged.connect(self.changed)
        self.finish_init()

    def update_preview(self) -> None:
        self.sample.setText(decorate.bates_label(self.prefix.text(), self.start.value(), self.digits.value(),
                                                 self.suffix.text()))
        super().update_preview()

    def apply(self, doc, pnos, preview_of=None):
        start = self.start.value()
        if preview_of is not None:
            start += self.pages().index(preview_of)
        return decorate.bates(doc, prefix=self.prefix.text(), start=start, digits=self.digits.value(),
                              suffix=self.suffix.text(), position=self.position.currentData(),
                              fontsize=self.size.value(), color=self.color.color(), pnos=pnos)
