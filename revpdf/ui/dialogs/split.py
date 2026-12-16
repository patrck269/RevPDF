"""Split document into several files."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import (
    QButtonGroup,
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
)

from revpdf.core.ops import pages


def write_split(doc, mode: str, folder: str, stem: str, *, count: int = 1, ranges_text: str = "") -> list[str]:
    """Split and write the parts; returns written paths. Raises ValueError/CommandError."""
    ranges = pages.parse_range_groups(ranges_text, doc.page_count) if mode == "ranges" else None
    parts = pages.split(doc, mode, count=count, ranges=ranges, stem=stem)
    os.makedirs(folder, exist_ok=True)
    out = []
    for name, data in parts:
        p = os.path.join(folder, name)
        Path(p).write_bytes(data)
        out.append(p)
    return out


class SplitDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        s = tab.session
        self.setWindowTitle("Split Document")
        self.r_count = QRadioButton("Number of pages per file:")
        self.count = QSpinBox()
        self.count.setRange(1, max(s.doc.page_count, 1))
        self.r_bm = QRadioButton("Top-level bookmarks")
        self.r_bm.setEnabled(bool(s.doc.get_toc()))
        self.r_ranges = QRadioButton("Page ranges (one file per comma-separated range):")
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText("e.g. 1-3, 4-10, 11-")
        self.ranges.textEdited.connect(lambda _t: self.r_ranges.setChecked(True))
        grp = QButtonGroup(self)
        for b in (self.r_count, self.r_bm, self.r_ranges):
            grp.addButton(b)
        self.r_count.setChecked(True)
        src = s.source_path
        self.folder = QLineEdit(os.path.dirname(src) if src else str(Path.home() / "Documents"))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        self.stem = QLineEdit(Path(s.title).stem)
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(browse)
        crow = QHBoxLayout()
        crow.addWidget(self.r_count)
        crow.addWidget(self.count)
        crow.addStretch(1)
        form = QFormLayout()
        form.addRow("Output folder:", frow)
        form.addRow("File name prefix:", self.stem)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(crow)
        lay.addWidget(self.r_bm)
        lay.addWidget(self.r_ranges)
        lay.addWidget(self.ranges)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Output Folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def accept(self) -> None:
        from revpdf.core.session import CommandError

        mode = "count" if self.r_count.isChecked() else "bookmarks" if self.r_bm.isChecked() else "ranges"
        try:
            written = write_split(self.tab.session.doc, mode, self.folder.text(), self.stem.text() or "part",
                                  count=self.count.value(), ranges_text=self.ranges.text())
        except (ValueError, CommandError, OSError) as e:
            self.win.warn(str(e))
            return
        self.win.info(f"Created {len(written)} files in {self.folder.text()}.")
        super().accept()
