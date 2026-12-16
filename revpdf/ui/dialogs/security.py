"""Password security: encrypt, remove, or enter the owner password."""
from __future__ import annotations

import pymupdf
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from revpdf.core.ops import security
from revpdf.core.session import CommandError


def _pw() -> QLineEdit:
    e = QLineEdit()
    e.setEchoMode(QLineEdit.EchoMode.Password)
    return e


class SecurityDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        s = tab.session
        self.setWindowTitle("Document Security")
        status = security.describe(s.doc)
        if s.security is not None:
            status += " (changes pending: applied when the file is saved)"
        self.status = QLabel(f"Current security: {status}")
        self.status.setWordWrap(True)

        self.owner_box = QGroupBox("Owner password")
        ob = QHBoxLayout(self.owner_box)
        self.owner_entry = _pw()
        unlock = QPushButton("Enter Owner Password")
        unlock.clicked.connect(self._unlock)
        ob.addWidget(self.owner_entry, 1)
        ob.addWidget(unlock)
        self.owner_box.setVisible(s.auth_level == 2)

        self.enc_box = QGroupBox("Encrypt with password")
        form = QFormLayout(self.enc_box)
        self.user_pw, self.user_pw2 = _pw(), _pw()
        self.owner_pw, self.owner_pw2 = _pw(), _pw()
        form.addRow("Password to open:", self.user_pw)
        form.addRow("Confirm:", self.user_pw2)
        form.addRow("Permissions password:", self.owner_pw)
        form.addRow("Confirm:", self.owner_pw2)
        grid = QGridLayout()
        self.perm_boxes = {}
        for i, (bit, label) in enumerate(security.PERMISSIONS):
            cb = QCheckBox(label)
            cb.setChecked(bit in (pymupdf.PDF_PERM_PRINT, pymupdf.PDF_PERM_PRINT_HQ, pymupdf.PDF_PERM_ACCESSIBILITY))
            self.perm_boxes[bit] = cb
            grid.addWidget(cb, i // 2, i % 2)
        form.addRow(QLabel("Allowed with only the open password:"))
        form.addRow(grid)
        self.alg = QComboBox()
        self.alg.addItem("AES 256-bit (Acrobat X and later)", True)
        self.alg.addItem("AES 128-bit (Acrobat 7 and later)", False)
        form.addRow("Encryption:", self.alg)
        apply_btn = QPushButton("Apply Password Security")
        apply_btn.clicked.connect(self._apply)
        remove_btn = QPushButton("Remove Security")
        remove_btn.clicked.connect(self._remove)
        remove_btn.setEnabled(bool(status.lower() != "no security"))
        self.note = QLabel("Security changes apply when the file is saved.")
        btns = QHBoxLayout()
        btns.addWidget(apply_btn)
        btns.addWidget(remove_btn)
        btns.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.status)
        lay.addWidget(self.owner_box)
        lay.addWidget(self.enc_box)
        lay.addLayout(btns)
        lay.addWidget(self.note)
        lay.addWidget(bb)
        self._sync_enabled()

    def _sync_enabled(self) -> None:
        locked = self.tab.session.auth_level == 2
        self.enc_box.setEnabled(not locked)
        for b in self.findChildren(QPushButton):
            if b.text() in ("Apply Password Security", "Remove Security"):
                b.setEnabled(not locked and (b.text() != "Remove Security" or
                                             security.describe(self.tab.session.doc) != "No security"))

    def _unlock(self) -> None:
        if self.tab.session.unlock(self.owner_entry.text()):
            self.owner_box.hide()
            self.win.refresh_actions()
            self._sync_enabled()
            self.win.status("Owner password accepted: all permissions are available.")
        else:
            self.win.warn("Incorrect owner password.")

    def settings_from_form(self):
        if self.user_pw.text() != self.user_pw2.text():
            raise CommandError("The open passwords do not match")
        if self.owner_pw.text() != self.owner_pw2.text():
            raise CommandError("The permissions passwords do not match")
        perms = 0
        for bit, cb in self.perm_boxes.items():
            if cb.isChecked():
                perms |= bit
        return security.encrypt_settings(self.user_pw.text(), self.owner_pw.text(), perms, self.alg.currentData())

    def _apply(self) -> None:
        try:
            sec = self.settings_from_form()
        except CommandError as e:
            self.win.warn(str(e))
            return
        self.tab.session.set_security(sec)
        self.win.status("Password security will be applied when the file is saved.")
        self.accept()

    def _remove(self) -> None:
        self.tab.session.set_security(security.remove_settings())
        self.win.status("Security will be removed when the file is saved.")
        self.accept()
