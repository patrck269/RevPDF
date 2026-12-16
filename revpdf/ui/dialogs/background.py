"""Background dialog: page color and/or image behind the content."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QCheckBox

from revpdf.core.ops import decorate
from revpdf.ui.dialogs.page_decor import IMAGE_FILTER, ColorButton, DecorDialog, FileField


class BackgroundDialog(DecorDialog):
    title = "Background"

    def __init__(self, parent, tab):
        super().__init__(parent, tab)
        self.use_color = QCheckBox("Color", self)
        self.use_color.setChecked(True)
        self.use_color.toggled.connect(self.changed)
        self.color = ColorButton((1.0, 1.0, 0.85), self)
        self.color.on_change = self.changed
        self.form.addRow(self.use_color, self.color)
        self.use_image = QCheckBox("Image", self)
        self.use_image.toggled.connect(self.changed)
        self.image = FileField(IMAGE_FILTER, self)
        self.image.edit.textChanged.connect(lambda _t: (self.use_image.setChecked(True), self.changed()))
        self.form.addRow(self.use_image, self.image)
        self.finish_init()

    def validate(self) -> str | None:
        if not self.use_color.isChecked() and not self.use_image.isChecked():
            return "Choose a color or an image"
        if self.use_image.isChecked():
            p = self.image.path()
            if not p:
                return "Choose an image"
            if not os.path.isfile(p):
                return f"File not found: {p}"
        return None

    def apply(self, doc, pnos, preview_of=None):
        return decorate.background(doc, pnos, color=self.color.color() if self.use_color.isChecked() else None,
                                   image=self.image.path() if self.use_image.isChecked() else None)
