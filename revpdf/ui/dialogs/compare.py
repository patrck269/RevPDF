"""Compare Files: choose the old and new documents from open tabs or files."""
from __future__ import annotations

import os
from pathlib import Path

import pymupdf
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.session import CommandError

FILTER = "PDF and images (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.xps *.epub);;All files (*)"


def file_bytes(path: str, password_cb=None) -> bytes:
    """Decrypted PDF bytes of a file (non-PDF formats are converted)."""
    doc = pymupdf.open(path)
    try:
        if not doc.is_pdf:
            return doc.convert_to_pdf()
        if doc.needs_pass:
            rc = 0
            for _ in range(3):
                pw = password_cb() if password_cb else None
                if pw is None:
                    break
                rc = doc.authenticate(pw)
                if rc:
                    break
            if not rc:
                raise CommandError(f"{os.path.basename(path)}: incorrect password")
            if rc == 2 and not doc.permissions & pymupdf.PDF_PERM_COPY:
                raise CommandError(f"{os.path.basename(path)}: copying content is restricted by its security")
        return doc.tobytes(garbage=1, encryption=pymupdf.PDF_ENCRYPT_NONE)
    finally:
        doc.close()


def source_bytes(win, source) -> tuple[bytes, str]:
    """source: a DocumentTab or a file path -> (PDF bytes, title)."""
    if isinstance(source, str):
        from revpdf.ui.dialogs.password import ask_password

        name = os.path.basename(source)
        return file_bytes(source, lambda: ask_password(win, name)), Path(source).name
    if not source.session.can(pymupdf.PDF_PERM_COPY):
        raise CommandError(f"{source.session.title}: copying content is restricted by its security")
    return source.session.export_bytes(), source.session.title


class DocPicker(QWidget):
    def __init__(self, win, preselect: int, parent=None):
        super().__init__(parent)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(360)
        for tab in win.tabs_list():
            self.combo.addItem(tab.session.title, tab)
        if 0 <= preselect < self.combo.count():
            self.combo.setCurrentIndex(preselect)
        browse = QPushButton("Choose File…")
        browse.clicked.connect(self._browse)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.combo, 1)
        lay.addWidget(browse)

    def _browse(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Choose File", "", FILTER)
        if p:
            self.combo.addItem(f"{os.path.basename(p)} ({os.path.dirname(p)})", p)
            self.combo.setCurrentIndex(self.combo.count() - 1)

    def source(self):
        return self.combo.currentData()


class CompareDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Compare Files")
        cur = win.tabs_list().index(win.current_tab()) if win.current_tab() is not None else -1
        self.old = DocPicker(win, cur, self)
        self.new = DocPicker(win, cur + 1 if cur + 1 < len(win.tabs_list()) else cur - 1, self)
        form = QFormLayout()
        form.addRow("Old document:", self.old)
        form.addRow("New document:", self.new)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText("Compare")
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        for p in (self.old, self.new):
            p.combo.currentIndexChanged.connect(self._sync)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.bb)
        self._sync()

    def _sync(self) -> None:
        ok = self.old.source() is not None and self.new.source() is not None
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def sources(self):
        return self.old.source(), self.new.source()
