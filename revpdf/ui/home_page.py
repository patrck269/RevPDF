"""Start page shown when no document is open."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from revpdf.settings import settings
from revpdf.ui.icons import icon


class HomePage(QWidget):
    open_requested = Signal()
    path_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        title = QLabel("RevPDF", self)
        f = QFont(title.font())
        f.setPointSize(24)
        f.setBold(True)
        title.setFont(f)
        sub = QLabel("Open a PDF, an image or drop files here.", self)
        btn = QPushButton(icon("folder-open"), "Open File…", self)
        btn.setIconSize(QSize(20, 20))
        btn.clicked.connect(self.open_requested)
        self.recent = QListWidget(self)
        self.recent.itemActivated.connect(lambda it: self.path_requested.emit(it.data(Qt.ItemDataRole.UserRole)))
        top = QHBoxLayout()
        top.addWidget(btn)
        top.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 30, 40, 30)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addLayout(top)
        lay.addSpacing(16)
        lay.addWidget(QLabel("Recent files", self))
        lay.addWidget(self.recent, 1)
        self.reload()

    def reload(self) -> None:
        self.recent.clear()
        for p in settings.recent_files:
            it = QListWidgetItem(icon("file-text"), f"{os.path.basename(p)}    —    {os.path.dirname(p)}")
            it.setData(Qt.ItemDataRole.UserRole, p)
            if not os.path.exists(p):
                it.setForeground(Qt.GlobalColor.gray)
            self.recent.addItem(it)
