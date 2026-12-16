"""Create a self-signed digital ID (PKCS#12 .pfx file)."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import (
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

from revpdf.core.ops import sign
from revpdf.core.session import CommandError
from revpdf.settings import settings


def default_id_dir() -> Path:
    d = Path.home() / "Documents" / "RevPDF Digital IDs"
    return d


class CreateIdDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.created_path: str | None = None
        self.setWindowTitle("Create Digital ID")
        self.name = QLineEdit(settings.author)
        self.email = QLineEdit()
        self.org = QLineEdit()
        self.years = QSpinBox()
        self.years.setRange(1, 30)
        self.years.setValue(5)
        self.path = QLineEdit(str(default_id_dir() / f"{settings.author or 'MyID'}.pfx"))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        prow = QHBoxLayout()
        prow.addWidget(self.path, 1)
        prow.addWidget(browse)
        self.pw, self.pw2 = QLineEdit(), QLineEdit()
        for e in (self.pw, self.pw2):
            e.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("Name:", self.name)
        form.addRow("Email:", self.email)
        form.addRow("Organization:", self.org)
        form.addRow("Valid for (years):", self.years)
        form.addRow("Save to:", prow)
        form.addRow("Password:", self.pw)
        form.addRow("Confirm password:", self.pw2)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _browse(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Save Digital ID", self.path.text(), "Digital ID (*.pfx *.p12)")
        if p:
            self.path.setText(p)

    def accept(self) -> None:
        if self.pw.text() != self.pw2.text():
            self.win.warn("The passwords do not match.")
            return
        if len(self.pw.text()) < 6:
            self.win.warn("Use a password of at least 6 characters.")
            return
        path = self.path.text().strip()
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            sign.create_self_signed(path, self.pw.text().encode("utf-8"), common_name=self.name.text(),
                                    email=self.email.text(), org=self.org.text(), years=self.years.value())
        except (CommandError, OSError, ValueError) as e:
            self.win.warn(str(e))
            return
        self.created_path = path
        self.win.info(f"Digital ID created:\n{path}\n\nKeep this file and its password safe.")
        super().accept()
