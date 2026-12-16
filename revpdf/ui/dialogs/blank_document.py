"""New blank document: page size, orientation, page count."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QSpinBox, QVBoxLayout

from revpdf.ui.dialogs.insert_pages import PAGE_SIZES


class BlankDocumentDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("New Blank Document")
        self.size = QComboBox()
        for label, w, h in PAGE_SIZES:
            self.size.addItem(label, (w, h))
        self.size.addItem("Custom", None)
        self.w = QDoubleSpinBox()
        self.h = QDoubleSpinBox()
        for s, v in ((self.w, PAGE_SIZES[0][1]), (self.h, PAGE_SIZES[0][2])):
            s.setRange(36, 14400)
            s.setSuffix(" pt")
            s.setValue(v)
            s.setEnabled(False)
        self.size.currentIndexChanged.connect(self._size_changed)
        self.orientation = QComboBox()
        self.orientation.addItems(["Portrait", "Landscape"])
        self.count = QSpinBox()
        self.count.setRange(1, 999)
        dims = QHBoxLayout()
        dims.addWidget(self.w)
        dims.addWidget(self.h)
        form = QFormLayout()
        form.addRow("Page size:", self.size)
        form.addRow("Width × height:", dims)
        form.addRow("Orientation:", self.orientation)
        form.addRow("Number of pages:", self.count)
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
        if self.orientation.currentIndex() == 1:
            return (max(w, h), min(w, h))
        return (min(w, h), max(w, h))

    def page_count(self) -> int:
        return self.count.value()
