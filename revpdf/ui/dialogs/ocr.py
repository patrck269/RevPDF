"""Recognize Text (OCR) options."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from revpdf import paths
from revpdf.core.ops import ocr
from revpdf.settings import settings
from revpdf.ui.dialogs.export_images import PageRangePicker


class OcrDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Recognize Text (OCR)")
        self.range = PageRangePicker(tab.session.doc.page_count, tab.view.current_page)
        self.language = QComboBox()
        langs = ocr.languages(str(paths.tessdata_dir()))
        self.language.addItems(langs)
        if settings.ocr_language in langs:
            self.language.setCurrentText(settings.ocr_language)
        self.skip = QCheckBox("Skip pages that already contain text")
        self.skip.setChecked(True)
        hint = QLabel("More languages: Preferences > OCR language > Add language…")
        hint.setEnabled(False)
        form = QFormLayout()
        form.addRow("Pages:", self.range)
        form.addRow("Language:", self.language)
        form.addRow("", self.skip)
        form.addRow("", hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Recognize")
        bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(langs))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)
        self.result_pnos: list[int] = []

    def _ok(self) -> None:
        try:
            self.result_pnos = self.range.pnos()
        except ValueError as e:
            self.win.warn(str(e))
            return
        self.accept()

    def values(self) -> tuple[list[int], str, bool]:
        return self.result_pnos, self.language.currentText(), self.skip.isChecked()
