"""Digitally sign: choose identity (PFX or Windows store), reason, location, appearance."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from revpdf.core.ops import sign
from revpdf.core.session import CommandError
from revpdf.paths import signatures_dir
from revpdf.settings import settings


@dataclass
class SignRequest:
    identity: sign.Identity
    reason: str
    location: str
    image_png: bytes | None
    certify: bool


class SignDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Sign With Certificate")
        self.r_pfx = QRadioButton("Digital ID file (.pfx, .p12)")
        self.r_store = QRadioButton("Windows certificate store")
        grp = QButtonGroup(self)
        grp.addButton(self.r_pfx)
        grp.addButton(self.r_store)
        self.pfx_path = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        prow = QHBoxLayout()
        prow.addWidget(self.pfx_path, 1)
        prow.addWidget(browse)
        self.pfx_pw = QLineEdit()
        self.pfx_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.store = QComboBox()
        self.identities = sign.list_store_identities()
        for ident in self.identities:
            self.store.addItem(ident.subject, ident.thumbprint)
        self.r_store.setEnabled(bool(self.identities))
        self.r_store.setChecked(bool(self.identities))
        self.r_pfx.setChecked(not self.identities)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("e.g. I approve this document")
        self.location = QLineEdit()
        self.appearance = QComboBox()
        self.appearance.setIconSize(QSize(96, 32))
        self.appearance.addItem("Text only", None)
        for p in sorted(signatures_dir().glob("*.png")):
            self.appearance.addItem(QIcon(QPixmap(str(p))), p.stem[:8], str(p))
        self.certify = QCheckBox("Certify (lock the document except for form filling)")
        form = QFormLayout()
        form.addRow(self.r_pfx)
        form.addRow("File:", prow)
        form.addRow("Password:", self.pfx_pw)
        form.addRow(self.r_store)
        form.addRow("Certificate:", self.store)
        form.addRow("Reason:", self.reason)
        form.addRow("Location:", self.location)
        form.addRow("Appearance image:", self.appearance)
        form.addRow("", self.certify)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = bb.addButton("Sign", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)
        self.request: SignRequest | None = None
        if settings.tsa_url:
            self.setToolTip(f"Timestamps from {settings.tsa_url}")

    def _browse(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Digital ID", self.pfx_path.text(), "Digital ID (*.pfx *.p12)")
        if p:
            self.pfx_path.setText(p)
            self.r_pfx.setChecked(True)

    def build_request(self) -> SignRequest:
        if self.r_pfx.isChecked():
            path = self.pfx_path.text().strip()
            if not path or not Path(path).exists():
                raise CommandError("Choose a digital ID file")
            pw = self.pfx_pw.text().encode("utf-8")
            subject = sign.pfx_subject(path, pw or None)
            ident = sign.Identity("pfx", path, pw or None, None, subject)
        else:
            i = self.store.currentIndex()
            if i < 0:
                raise CommandError("Choose a certificate")
            ident = self.identities[i]
        img = self.appearance.currentData()
        png = Path(img).read_bytes() if img else None
        return SignRequest(ident, self.reason.text().strip(), self.location.text().strip(), png,
                           self.certify.isChecked())

    def accept(self) -> None:
        try:
            self.request = self.build_request()
        except CommandError as e:
            self.win.warn(str(e))
            return
        super().accept()
