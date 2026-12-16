"""PDF/A conformance report (non-modal)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from revpdf.core.ops.pdfa import CHECK_LABEL, Finding
from revpdf.ui.icons import icon


class PdfaReportDialog(QDialog):
    def __init__(self, parent, title: str, findings: list[Finding], note: str = ""):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"PDF/A Check - {title}")
        self.resize(720, 380)
        passed = sum(f.ok for f in findings)
        ok = passed == len(findings)
        head = QLabel(f"<b>{'Passed' if ok else 'Failed'}</b>: {passed} of {len(findings)} rules met. "
                      f"<br><i>{CHECK_LABEL}</i>" + (f"<br>{note}" if note else ""))
        head.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Rule", "Result", "Details"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        for f in findings:
            it = QTreeWidgetItem([f.rule, "Pass" if f.ok else "Fail", f.detail])
            it.setIcon(1, icon("check" if f.ok else "x"))
            it.setToolTip(2, f.detail)
            self.tree.addTopLevelItem(it)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.close)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(self.tree, 1)
        lay.addWidget(bb)
