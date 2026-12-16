"""Link dialog: Go to page / Open web page / Open file."""
from __future__ import annotations

import pymupdf
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from revpdf.core import geometry


class LinkDialog(QDialog):
    def __init__(self, parent, view, target: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("Edit Link" if target else "Create Link")
        self.view = view
        lay = QVBoxLayout(self)
        grid = QGridLayout()
        self.kind = QButtonGroup(self)
        self.r_page = QRadioButton("Go to a &page view", self)
        self.r_uri = QRadioButton("Open a &web page", self)
        self.r_file = QRadioButton("Open a &file", self)
        for i, b in enumerate((self.r_page, self.r_uri, self.r_file)):
            self.kind.addButton(b, i)
        self.page = QSpinBox(self)
        self.page.setRange(1, max(view.page_count(), 1))
        self.page.setValue(view.current_page + 1)
        self.uri = QLineEdit(self)
        self.uri.setPlaceholderText("https://")
        self.file = QLineEdit(self)
        browse = QPushButton("Browse…", self)
        browse.clicked.connect(self._browse)
        frow = QWidget(self)
        fl = QHBoxLayout(frow)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.file, 1)
        fl.addWidget(browse)
        grid.addWidget(self.r_page, 0, 0)
        grid.addWidget(self.page, 0, 1)
        grid.addWidget(self.r_uri, 1, 0)
        grid.addWidget(self.uri, 1, 1)
        grid.addWidget(self.r_file, 2, 0)
        grid.addWidget(frow, 2, 1)
        lay.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._to = None
        self.r_page.setChecked(True)
        if target:
            kind = target.get("kind")
            if kind == pymupdf.LINK_URI:
                self.r_uri.setChecked(True)
                self.uri.setText(target.get("uri", ""))
            elif kind in (pymupdf.LINK_LAUNCH, pymupdf.LINK_GOTOR):
                self.r_file.setChecked(True)
                self.file.setText(target.get("file", ""))
            elif kind == pymupdf.LINK_GOTO and target.get("page", -1) >= 0:
                self.page.setValue(target["page"] + 1)
                self._to = target.get("to")
                self._orig_page = target["page"]
        self.resize(460, self.sizeHint().height())

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose File")
        if path:
            self.file.setText(path)
            self.r_file.setChecked(True)

    def _accept(self) -> None:
        if self.result_target() is not None:
            self.accept()

    def result_target(self) -> dict | None:
        if self.r_uri.isChecked():
            uri = self.uri.text().strip()
            if not uri:
                return None
            if "://" not in uri and not uri.startswith("mailto:"):
                uri = "https://" + uri
            return {"kind": pymupdf.LINK_URI, "uri": uri}
        if self.r_file.isChecked():
            f = self.file.text().strip()
            return {"kind": pymupdf.LINK_LAUNCH, "file": f} if f else None
        pno = self.page.value() - 1
        if self._to is not None and getattr(self, "_orig_page", None) == pno:
            to = pymupdf.Point(self._to)
        else:
            to = geometry.to_pdf(self.view.page_geom(pno), pymupdf.Point(0, 0))  # top-left as shown
        return {"kind": pymupdf.LINK_GOTO, "page": pno, "to": to}


def ask_link(parent, view, target: dict | None = None) -> dict | None:
    dlg = LinkDialog(parent, view, target)
    return dlg.result_target() if dlg.exec() == QDialog.DialogCode.Accepted else None
