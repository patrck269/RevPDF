"""Insert pages: from file, blank pages."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

PAGE_SIZES = [("Letter (8.5 × 11 in)", 612, 792), ("Legal (8.5 × 14 in)", 612, 1008), ("A4 (210 × 297 mm)", 595, 842),
              ("A3 (297 × 420 mm)", 842, 1191)]


class PositionPicker(QWidget):
    """Where to insert: before/after page N, first, last -> 0-based insertion index."""

    def __init__(self, page_count: int, current: int, parent=None):
        super().__init__(parent)
        self.count = page_count
        self.where = QComboBox()
        self.where.addItems(["After page", "Before page", "At the beginning", "At the end"])
        self.page = QSpinBox()
        self.page.setRange(1, max(page_count, 1))
        self.page.setValue(current + 1)
        self.where.currentIndexChanged.connect(lambda i: self.page.setEnabled(i < 2))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.where)
        lay.addWidget(self.page)

    def index(self) -> int:
        i = self.where.currentIndex()
        if i == 0:
            return self.page.value()
        if i == 1:
            return self.page.value() - 1
        if i == 2:
            return 0
        return self.count


class InsertFileDialog(QDialog):
    def __init__(self, parent, page_count: int, current: int, path: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Insert Pages From File")
        self.path = QLineEdit(path)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        self.range = QLineEdit()
        self.range.setPlaceholderText("All pages (or e.g. 1-3, 5)")
        self.pos = PositionPicker(page_count, current)
        form = QFormLayout()
        form.addRow("File:", row)
        form.addRow("Pages:", self.range)
        form.addRow("Insert:", self.pos)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _browse(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Insert From File", os.path.dirname(self.path.text()),
                                           "PDF and images (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.xps *.epub)")
        if p:
            self.path.setText(p)


class BlankPageDialog(QDialog):
    def __init__(self, parent, page_count: int, current: int, current_size: tuple[float, float]):
        super().__init__(parent)
        self.setWindowTitle("Insert Blank Pages")
        self.size = QComboBox()
        self.size.addItem(f"Same as current page ({current_size[0]:.0f} × {current_size[1]:.0f} pt)", current_size)
        for label, w, h in PAGE_SIZES:
            self.size.addItem(label, (w, h))
        self.size.addItem("Custom", None)
        self.w = QDoubleSpinBox()
        self.h = QDoubleSpinBox()
        for s, v in ((self.w, current_size[0]), (self.h, current_size[1])):
            s.setRange(36, 14400)
            s.setSuffix(" pt")
            s.setValue(v)
            s.setEnabled(False)
        self.size.currentIndexChanged.connect(self._size_changed)
        self.landscape = QComboBox()
        self.landscape.addItems(["Portrait", "Landscape"])
        self.landscape.setCurrentIndex(1 if current_size[0] > current_size[1] else 0)
        self.count = QSpinBox()
        self.count.setRange(1, 999)
        self.pos = PositionPicker(page_count, current)
        dims = QHBoxLayout()
        dims.addWidget(self.w)
        dims.addWidget(self.h)
        form = QFormLayout()
        form.addRow("Page size:", self.size)
        form.addRow("Width × height:", dims)
        form.addRow("Orientation:", self.landscape)
        form.addRow("Number of pages:", self.count)
        form.addRow("Insert:", self.pos)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _size_changed(self, _i: int) -> None:
        data = self.size.currentData()
        custom = data is None
        self.w.setEnabled(custom)
        self.h.setEnabled(custom)
        if not custom:
            self.w.setValue(data[0])
            self.h.setValue(data[1])

    def page_size(self) -> tuple[float, float]:
        w, h = self.w.value(), self.h.value()
        if self.landscape.currentIndex() == 1:
            return (max(w, h), min(w, h))
        return (min(w, h), max(w, h))
