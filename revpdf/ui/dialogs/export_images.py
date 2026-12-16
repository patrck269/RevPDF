"""Export pages as PNG/JPEG/TIFF images; also hosts the shared page-range picker."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.ops import pages

FORMATS = [("PNG", "png"), ("JPEG", "jpg"), ("TIFF", "tiff")]


class PageRangePicker(QWidget):
    """All pages / current page / a typed range -> 0-based page list (ValueError on bad input)."""

    def __init__(self, page_count: int, current: int, parent=None):
        super().__init__(parent)
        self.count, self.current = page_count, current
        self.r_all = QRadioButton("All pages")
        self.r_cur = QRadioButton(f"Current page ({current + 1})")
        self.r_range = QRadioButton("Pages:")
        self.range = QLineEdit()
        self.range.setPlaceholderText(f"e.g. 1-3, 5 (of {page_count})")
        self.range.textEdited.connect(lambda _t: self.r_range.setChecked(True))
        grp = QButtonGroup(self)
        for b in (self.r_all, self.r_cur, self.r_range):
            grp.addButton(b)
        self.r_all.setChecked(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.r_all)
        lay.addWidget(self.r_cur)
        row = QHBoxLayout()
        row.addWidget(self.r_range)
        row.addWidget(self.range, 1)
        lay.addLayout(row)

    def pnos(self) -> list[int]:
        if self.r_all.isChecked():
            return list(range(self.count))
        if self.r_cur.isChecked():
            return [self.current]
        return pages.parse_ranges(self.range.text(), self.count)


def default_folder(session) -> str:
    src = session.source_path
    return os.path.dirname(src) if src else str(Path.home() / "Documents")


class ExportImagesDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win = win
        s = tab.session
        self.setWindowTitle("Export Pages as Images")
        self.format = QComboBox()
        for label, key in FORMATS:
            self.format.addItem(label, key)
        self.dpi = QSpinBox()
        self.dpi.setRange(36, 1200)
        self.dpi.setSingleStep(50)
        self.dpi.setValue(150)
        self.dpi.setSuffix(" dpi")
        self.range = PageRangePicker(s.doc.page_count, tab.view.current_page)
        self.folder = QLineEdit(default_folder(s))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(browse)
        self.stem = QLineEdit(Path(s.title).stem)
        form = QFormLayout()
        form.addRow("Format:", self.format)
        form.addRow("Resolution:", self.dpi)
        form.addRow("Pages:", self.range)
        form.addRow("Folder:", frow)
        form.addRow("File name prefix:", self.stem)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)
        self.result_pnos: list[int] = []

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Export To Folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _ok(self) -> None:
        try:
            self.result_pnos = self.range.pnos()
        except ValueError as e:
            self.win.warn(str(e))
            return
        if not self.folder.text().strip() or not self.stem.text().strip():
            self.win.warn("Choose a folder and a file name prefix.")
            return
        self.accept()

    def values(self) -> tuple[list[int], str, str, str, int]:
        """(pnos, folder, stem, fmt, dpi)"""
        return (self.result_pnos, self.folder.text().strip(), self.stem.text().strip(),
                self.format.currentData(), self.dpi.value())
