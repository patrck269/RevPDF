"""Preferences dialog."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from revpdf.paths import tessdata_dir
from revpdf.settings import settings

ZOOMS = [("Fit Width", "fit_width"), ("Fit Page", "fit_page"), ("Actual Size", "actual"), ("100%", "100%"),
         ("125%", "125%"), ("150%", "150%")]
LAYOUTS = [("Single Page Continuous", "continuous"), ("Single Page", "single"), ("Two Pages", "two_up"),
           ("Two Pages Continuous", "two_up_continuous")]


def ocr_languages() -> list[str]:
    return sorted(p.stem for p in tessdata_dir().glob("*.traineddata"))


class PreferencesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        form = QFormLayout()
        self.author = QLineEdit(settings.author)
        form.addRow("Author name:", self.author)
        self.zoom = QComboBox()
        for label, key in ZOOMS:
            self.zoom.addItem(label, key)
        self.zoom.setCurrentIndex(max(0, [k for _, k in ZOOMS].index(settings.default_zoom)
                                      if settings.default_zoom in [k for _, k in ZOOMS] else 0))
        form.addRow("Default zoom:", self.zoom)
        self.layout_box = QComboBox()
        for label, key in LAYOUTS:
            self.layout_box.addItem(label, key)
        keys = [k for _, k in LAYOUTS]
        self.layout_box.setCurrentIndex(keys.index(settings.default_layout) if settings.default_layout in keys else 0)
        form.addRow("Default page layout:", self.layout_box)
        self.forms_js = QCheckBox("Run form JavaScript (calculations, formatting, validation)")
        self.forms_js.setChecked(settings.forms_js)
        form.addRow("", self.forms_js)
        self.highlight = QCheckBox("Highlight form fields")
        self.highlight.setChecked(settings.highlight_fields)
        form.addRow("", self.highlight)
        self.ocr = QComboBox()
        self._fill_ocr()
        add_lang = QPushButton("Add language…")
        add_lang.clicked.connect(self._add_language)
        row = QHBoxLayout()
        row.addWidget(self.ocr, 1)
        row.addWidget(add_lang)
        form.addRow("OCR language:", row)
        self.tsa = QLineEdit(settings.tsa_url)
        self.tsa.setPlaceholderText("e.g. http://timestamp.digicert.com (optional)")
        form.addRow("Timestamp server:", self.tsa)
        self.dpi = QSpinBox()
        self.dpi.setRange(72, 1200)
        self.dpi.setValue(settings.print_dpi)
        form.addRow("Print resolution (dpi):", self.dpi)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _fill_ocr(self) -> None:
        self.ocr.clear()
        langs = ocr_languages()
        self.ocr.addItems(langs)
        if settings.ocr_language in langs:
            self.ocr.setCurrentText(settings.ocr_language)

    def _add_language(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add OCR Language", "", "Tesseract language data (*.traineddata)")
        if path:
            shutil.copyfile(path, tessdata_dir() / Path(path).name)
            self._fill_ocr()
            self.ocr.setCurrentText(Path(path).stem)

    def accept(self) -> None:
        settings.author = self.author.text().strip()
        settings.default_zoom = self.zoom.currentData()
        settings.default_layout = self.layout_box.currentData()
        settings.forms_js = self.forms_js.isChecked()
        settings.highlight_fields = self.highlight.isChecked()
        if self.ocr.currentText():
            settings.ocr_language = self.ocr.currentText()
        settings.tsa_url = self.tsa.text().strip()
        settings.print_dpi = self.dpi.value()
        super().accept()
