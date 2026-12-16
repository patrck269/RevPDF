"""Page label rules editor."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
)

from revpdf.core.ops import pages

STYLES = [("1, 2, 3", "D"), ("i, ii, iii", "r"), ("I, II, III", "R"), ("a, b, c", "a"), ("A, B, C", "A"),
          ("None (prefix only)", "")]


class PageLabelsDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        self.count = tab.session.doc.page_count
        self.setWindowTitle("Page Labels")
        self.resize(560, 320)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Start page", "Style", "Prefix", "First number"])
        self.table.horizontalHeader().setStretchLastSection(True)
        add = QPushButton("Add Rule")
        rem = QPushButton("Remove Rule")
        add.clicked.connect(lambda: self.add_rule(self.tab.view.current_page, "D", "", 1))
        rem.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(row)
        lay.addWidget(bb)
        for rule in tab.session.doc.get_page_labels():
            self.add_rule(rule.get("startpage", 0), rule.get("style", ""), rule.get("prefix", ""),
                          rule.get("firstpagenum", 1))
        if self.table.rowCount() == 0:
            self.add_rule(0, "D", "", 1)

    def add_rule(self, start: int, style: str, prefix: str, first: int) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        sp = QSpinBox()
        sp.setRange(1, max(self.count, 1))
        sp.setValue(start + 1)
        st = QComboBox()
        for label, key in STYLES:
            st.addItem(label, key)
        st.setCurrentIndex(next((i for i, (_, k) in enumerate(STYLES) if k == style), 0))
        pf = QLineEdit(prefix)
        fn = QSpinBox()
        fn.setRange(1, 1_000_000)
        fn.setValue(first)
        for c, w in enumerate((sp, st, pf, fn)):
            self.table.setCellWidget(r, c, w)

    def rules(self) -> list[dict]:
        out = {}
        for r in range(self.table.rowCount()):
            start = self.table.cellWidget(r, 0).value() - 1
            out[start] = {"startpage": start, "style": self.table.cellWidget(r, 1).currentData(),
                          "prefix": self.table.cellWidget(r, 2).text(), "firstpagenum": self.table.cellWidget(r, 3).value()}
        return [out[k] for k in sorted(out)]

    def accept(self) -> None:
        rules = self.rules()
        if self.win.run_command("Page Labels", lambda d: pages.set_labels(d, rules), session=self.tab.session):
            super().accept()
