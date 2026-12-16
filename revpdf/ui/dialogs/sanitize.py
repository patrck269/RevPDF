"""Sanitize Document: choose which hidden data to remove."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from revpdf.core.ops.redact import SANITIZE_DEFAULTS

LABELS = {
    "metadata": "Document properties (author, title, …)",
    "xml_metadata": "XML metadata",
    "attached_files": "File attachment comments",
    "embedded_files": "Embedded files",
    "hidden_text": "Hidden text",
    "javascript": "JavaScript and actions",
    "thumbnails": "Embedded page thumbnails",
    "remove_links": "Links",
    "reset_fields": "Reset form fields to their default values",
}


class SanitizeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sanitize Document")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Remove the following hidden information when the file is saved:"))
        self.boxes = {}
        for key, default in SANITIZE_DEFAULTS.items():
            cb = QCheckBox(LABELS[key])
            cb.setChecked(default)
            self.boxes[key] = cb
            lay.addWidget(cb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def flags(self) -> dict[str, bool]:
        return {k: cb.isChecked() for k, cb in self.boxes.items()}
