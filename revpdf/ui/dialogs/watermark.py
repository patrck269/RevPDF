"""Watermark dialog: text or image, rotation, opacity, in front of or behind the page content."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QButtonGroup, QComboBox, QDoubleSpinBox, QHBoxLayout, QLineEdit, QRadioButton, QSpinBox, QWidget

from revpdf.core.ops import decorate
from revpdf.ui.dialogs.page_decor import IMAGE_FILTER, ColorButton, DecorDialog, FileField


class WatermarkDialog(DecorDialog):
    title = "Watermark"

    def __init__(self, parent, tab):
        super().__init__(parent, tab)
        src = QWidget(self)
        sl = QHBoxLayout(src)
        sl.setContentsMargins(0, 0, 0, 0)
        self.r_text = QRadioButton("Text", src)
        self.r_image = QRadioButton("Image", src)
        g = QButtonGroup(self)
        g.addButton(self.r_text)
        g.addButton(self.r_image)
        sl.addWidget(self.r_text)
        sl.addWidget(self.r_image)
        sl.addStretch(1)
        self.r_text.setChecked(True)
        self.r_text.toggled.connect(self.changed)
        self.form.addRow("Source:", src)
        self.text = QLineEdit("CONFIDENTIAL", self)
        self.text.textChanged.connect(self.changed)
        self.form.addRow("Text:", self.text)
        self.size = QDoubleSpinBox(self)
        self.size.setRange(6, 400)
        self.size.setValue(60)
        self.size.setSuffix(" pt")
        self.size.valueChanged.connect(self.changed)
        self.form.addRow("Font size:", self.size)
        self.color = ColorButton((0.8, 0.8, 0.8), self)
        self.color.on_change = self.changed
        self.form.addRow("Color:", self.color)
        self.image = FileField(IMAGE_FILTER, self)
        self.image.edit.textChanged.connect(lambda _t: (self.r_image.setChecked(True), self.changed()))
        self.form.addRow("Image:", self.image)
        self.scale = QSpinBox(self)
        self.scale.setRange(5, 100)
        self.scale.setValue(50)
        self.scale.setSuffix(" % of page width")
        self.scale.valueChanged.connect(self.changed)
        self.form.addRow("Image size:", self.scale)
        self.rotate = QSpinBox(self)
        self.rotate.setRange(-180, 180)
        self.rotate.setValue(45)
        self.rotate.setSuffix("°")
        self.rotate.valueChanged.connect(self.changed)
        self.form.addRow("Rotation:", self.rotate)
        self.opacity = QSpinBox(self)
        self.opacity.setRange(1, 100)
        self.opacity.setValue(30)
        self.opacity.setSuffix(" %")
        self.opacity.valueChanged.connect(self.changed)
        self.form.addRow("Opacity:", self.opacity)
        self.layer = QComboBox(self)
        self.layer.addItems(["In front of page content", "Behind page content"])
        self.layer.currentIndexChanged.connect(self.changed)
        self.form.addRow("Position:", self.layer)
        self.finish_init()

    def validate(self) -> str | None:
        if self.r_text.isChecked():
            return None if self.text.text().strip() else "Enter the watermark text"
        p = self.image.path()
        if not p:
            return "Choose an image"
        return None if os.path.isfile(p) else f"File not found: {p}"

    def apply(self, doc, pnos, preview_of=None):
        common = dict(opacity=self.opacity.value() / 100, rotate=self.rotate.value(),
                      overlay=self.layer.currentIndex() == 0)
        if self.r_text.isChecked():
            return decorate.watermark(doc, pnos, text=self.text.text(), fontsize=self.size.value(),
                                      color=self.color.color(), **common)
        return decorate.watermark(doc, pnos, image=self.image.path(), scale=self.scale.value() / 100, **common)
