"""Signatures panel: validation status of every certificate signature."""
from __future__ import annotations

import os
import shutil
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from revpdf.ui.panels.base import TabPanel

COLORS = {"green": QColor(30, 150, 60), "yellow": QColor(220, 180, 0), "orange": QColor(230, 120, 0),
          "red": QColor(200, 30, 30)}


def _dot(color: QColor) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(color)
    return QIcon(pm)


def validate_session(session):
    """Validate on a temp copy of the working file (the live handle stays untouched)."""
    from revpdf.core.ops import sign

    fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="revpdf-validate-")
    os.close(fd)
    try:
        shutil.copyfile(session.work, tmp)
        return sign.validate_file(tmp, session.password)
    finally:
        os.unlink(tmp)


class SignaturesPanel(TabPanel):
    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setWordWrap(True)
        self.info = QLabel("", self)
        self.info.setWordWrap(True)
        btn = QPushButton("Validate All", self)
        btn.clicked.connect(self.validate)
        row = QHBoxLayout()
        row.addWidget(btn)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(row)
        lay.addWidget(self.info)
        lay.addWidget(self.tree, 1)
        self._validated: dict[int, int] = {}  # id(session) -> revision validated
        self.results = []
        self.tree.itemClicked.connect(self._clicked)

    def on_tab(self, tab) -> None:
        self.tree.clear()
        self.results = []
        if tab is None:
            self.info.setText("")
            return
        if tab.session.has_signatures:
            self.info.setText("This document has signatures. Click Validate All to check them.")
            if self.isVisible():
                self.validate()
        else:
            self.info.setText("This document has no certificate signatures.")

    def on_changed(self, cs) -> None:
        if self.session is not None and self.results and cs.fields:
            self.info.setText("The document changed. Click Validate All to recheck the signatures.")

    def showEvent(self, ev):
        super().showEvent(ev)
        s = self.session
        if s is not None and s.has_signatures and self._validated.get(id(s)) != s.revision:
            self.validate()

    def validate(self) -> None:
        s = self.session
        if s is None:
            return
        res = self.win.run_long("Validating signatures…", lambda p: validate_session(s))
        if res is None:
            return
        self._validated[id(s)] = s.revision
        self.show_results(res)

    def show_results(self, results) -> None:
        self.results = results
        self.tree.clear()
        if not results:
            self.info.setText("This document has no certificate signatures.")
            return
        bad = sum(1 for r in results if r.level == "red")
        self.info.setText("At least one signature is invalid." if bad else f"{len(results)} signature(s) checked.")
        for r in results:
            it = QTreeWidgetItem([f"{r.field}: {r.summary}"])
            it.setIcon(0, _dot(COLORS[r.level]))
            it.setToolTip(0, r.summary)
            it.setData(0, Qt.ItemDataRole.UserRole, r.field)
            for line in (f"Signed by: {r.signer}",
                         f"Time: {r.signing_time:%Y-%m-%d %H:%M:%S %Z}" if r.signing_time else "Time: not reported",
                         f"Document intact: {'yes' if r.intact else 'no'}",
                         f"Signature valid: {'yes' if r.valid else 'no'}",
                         f"Signer trusted: {'yes' if r.trusted else 'no'}",
                         f"Changes after signing: {'yes' if r.modified_after else 'no'}"):
                it.addChild(QTreeWidgetItem([line]))
            self.tree.addTopLevelItem(it)

    def _clicked(self, item, _col=0) -> None:
        name = item.data(0, Qt.ItemDataRole.UserRole)
        if not name or self.session is None or self.view is None:
            return
        for page in self.session.doc:
            for w in page.widgets():
                if w.field_name == name:
                    self.view.goto(page.number, w.rect.tl)
                    return
