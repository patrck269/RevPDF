"""Create PDF From Images: image list, page size, margin."""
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
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from revpdf.ui.dialogs.insert_pages import PAGE_SIZES

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.webp);;All files (*)"


class CreateFromImagesDialog(QDialog):
    def __init__(self, parent, paths: list[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Create PDF From Images")
        self.resize(560, 420)
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        btns = QVBoxLayout()
        for text, fn in (("Add Images…", self._add), ("Remove", self._remove),
                         ("Move Up", lambda: self._move(-1)), ("Move Down", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        top = QHBoxLayout()
        top.addWidget(self.list, 1)
        top.addLayout(btns)
        self.size = QComboBox()
        self.size.addItem("Same as each image", None)
        for label, w, h in PAGE_SIZES:
            self.size.addItem(label, (w, h))
        self.orientation = QComboBox()
        self.orientation.addItems(["Portrait", "Landscape"])
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 144)
        self.margin.setSuffix(" pt")
        self.size.currentIndexChanged.connect(lambda _i: self.orientation.setEnabled(self.size.currentData() is not None))
        self.orientation.setEnabled(False)
        form = QFormLayout()
        form.addRow("Page size:", self.size)
        form.addRow("Orientation:", self.orientation)
        form.addRow("Margin:", self.margin)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText("Create")
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(top, 1)
        lay.addLayout(form)
        lay.addWidget(self.bb)
        self.list.model().rowsInserted.connect(self._sync)
        self.list.model().rowsRemoved.connect(self._sync)
        for p in paths or []:
            self._append(p)
        self._sync()

    def _append(self, path: str) -> None:
        it = QListWidgetItem(os.path.basename(path))
        it.setToolTip(path)
        it.setData(256, path)
        self.list.addItem(it)

    def _add(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Add Images", "", IMAGE_FILTER)
        for p in files:
            self._append(p)

    def _remove(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def _move(self, d: int) -> None:
        r = self.list.currentRow()
        if r < 0 or not 0 <= r + d < self.list.count():
            return
        it = self.list.takeItem(r)
        self.list.insertItem(r + d, it)
        self.list.setCurrentRow(r + d)

    def _sync(self, *_a) -> None:
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self.list.count() > 0)

    def paths(self) -> list[str]:
        return [self.list.item(i).data(256) for i in range(self.list.count())]

    def page_size(self) -> tuple[float, float] | None:
        s = self.size.currentData()
        if s is None:
            return None
        w, h = min(s), max(s)
        return (h, w) if self.orientation.currentIndex() == 1 else (w, h)

    def margin_pt(self) -> float:
        return self.margin.value()
