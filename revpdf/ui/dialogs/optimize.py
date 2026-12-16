"""Reduce File Size: quality preset."""
from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QRadioButton, QVBoxLayout

from revpdf.core.ops.optimize import PRESETS

DESCRIPTIONS = {
    "High": "High quality: images above 300 dpi resampled to 200 dpi, JPEG quality 85",
    "Medium": "Medium: images above 225 dpi resampled to 150 dpi, JPEG quality 75",
    "Low": "Smallest file: images above 144 dpi resampled to 96 dpi, JPEG quality 60",
}


class OptimizeDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Reduce File Size")
        lay = QVBoxLayout(self)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        for name in PRESETS:
            b = QRadioButton(DESCRIPTIONS[name])
            self.group.addButton(b)
            self.buttons[name] = b
            lay.addWidget(b)
        self.buttons["Medium"].setChecked(True)
        self.subset = QCheckBox("Remove unused characters from embedded fonts")
        self.subset.setChecked(True)
        lay.addWidget(self.subset)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Save As…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def preset(self) -> str:
        return next(n for n, b in self.buttons.items() if b.isChecked())
