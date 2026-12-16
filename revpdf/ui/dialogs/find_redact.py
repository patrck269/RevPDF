"""Find Text & Redact: search phrases or patterns, review hits, mark the checked ones."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from revpdf.core.ops import redact


class FindRedactDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        self.setWindowTitle("Find Text & Redact")
        self.resize(560, 560)
        self.r_phrases = QRadioButton("Words or phrases (one per line)")
        self.r_patterns = QRadioButton("Patterns")
        grp = QButtonGroup(self)
        grp.addButton(self.r_phrases)
        grp.addButton(self.r_patterns)
        self.r_phrases.setChecked(True)
        self.phrases = QPlainTextEdit()
        self.phrases.setPlaceholderText("Confidential\nJohn Smith")
        self.presets = {}
        prow = QVBoxLayout()
        for name in redact.PRESETS:
            cb = QCheckBox(name)
            cb.toggled.connect(lambda on: on and self.r_patterns.setChecked(True))
            self.presets[name] = cb
            prow.addWidget(cb)
        self.custom = QPlainTextEdit()
        self.custom.setPlaceholderText("Custom regular expressions, one per line (optional)")
        self.custom.setMaximumHeight(60)
        self.custom.textChanged.connect(lambda: self.custom.toPlainText().strip() and self.r_patterns.setChecked(True))
        self.case = QCheckBox("Match case")
        search = QPushButton("Search")
        search.clicked.connect(self.search)
        self.results = QTreeWidget()
        self.results.setHeaderLabels(["Page", "Text"])
        self.count = QLabel("")
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.mark_btn = bb.addButton("Mark Checked Results", QDialogButtonBox.ButtonRole.ApplyRole)
        self.mark_btn.setEnabled(False)
        self.mark_btn.clicked.connect(self.mark_checked)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.r_phrases)
        lay.addWidget(self.phrases)
        lay.addWidget(self.r_patterns)
        lay.addLayout(prow)
        lay.addWidget(self.custom)
        row = QHBoxLayout()
        row.addWidget(self.case)
        row.addStretch(1)
        row.addWidget(search)
        lay.addLayout(row)
        lay.addWidget(self.results, 1)
        lay.addWidget(self.count)
        lay.addWidget(bb)
        self.hits = []

    def patterns(self) -> tuple[list[str], bool]:
        if self.r_phrases.isChecked():
            return [l.strip() for l in self.phrases.toPlainText().splitlines() if l.strip()], False
        pats = [redact.PRESETS[n] for n, cb in self.presets.items() if cb.isChecked()]
        pats += [l.strip() for l in self.custom.toPlainText().splitlines() if l.strip()]
        return pats, True

    def search(self) -> None:
        pats, regex = self.patterns()
        if not pats:
            self.win.warn("Enter something to search for.")
            return
        doc = self.tab.session.doc
        hits = self.win.run_long("Searching…", lambda p: redact.find_matches(doc, pats, regex, p, self.case.isChecked()))
        self.set_hits(hits or [])

    def set_hits(self, hits) -> None:
        self.hits = hits
        self.results.clear()
        for i, (pno, rect, text) in enumerate(hits):
            it = QTreeWidgetItem([str(pno + 1), text])
            it.setCheckState(0, Qt.CheckState.Checked)
            it.setData(0, Qt.ItemDataRole.UserRole, i)
            self.results.addTopLevelItem(it)
        self.count.setText(f"{len(hits)} match{'es' if len(hits) != 1 else ''}")
        self.mark_btn.setEnabled(bool(hits))

    def checked_hits(self):
        out = []
        for i in range(self.results.topLevelItemCount()):
            it = self.results.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                pno, rect, _t = self.hits[it.data(0, Qt.ItemDataRole.UserRole)]
                out.append((pno, rect))
        return out

    def mark_checked(self) -> None:
        hits = self.checked_hits()
        if not hits:
            return
        if self.win.run_command("Mark for Redaction", lambda d: redact.mark_many(d, hits), session=self.tab.session):
            self.win.status(f"Marked {len(hits)} areas. Use Apply Redactions to remove them.")
            self.accept()
