"""Document properties: description (editable), security summary, fonts."""
from __future__ import annotations

import os

import pymupdf
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.progress import tick
from revpdf.core.session import ChangeSet

PERMS = [
    (pymupdf.PDF_PERM_PRINT, "Printing"),
    (pymupdf.PDF_PERM_PRINT_HQ, "High-quality printing"),
    (pymupdf.PDF_PERM_MODIFY, "Changing the document"),
    (pymupdf.PDF_PERM_COPY, "Content copying"),
    (pymupdf.PDF_PERM_ANNOTATE, "Commenting"),
    (pymupdf.PDF_PERM_FORM, "Filling of form fields"),
    (pymupdf.PDF_PERM_ACCESSIBILITY, "Content accessibility"),
    (pymupdf.PDF_PERM_ASSEMBLE, "Document assembly"),
]


def _fmt_date(s: str) -> str:
    s = (s or "").replace("D:", "")
    if len(s) >= 14 and s[:14].isdigit():
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}"
    return s


def collect_fonts(doc, progress=None) -> list[tuple]:
    seen: dict[str, tuple] = {}
    n = doc.page_count
    for i in range(n):
        tick(progress, i, n)
        for xref, ext, ftype, basefont, name, enc, *_ in doc.get_page_fonts(i):
            key = f"{basefont}|{ftype}"
            if key not in seen:
                embedded = ext not in ("n/a", "")
                seen[key] = (basefont, ftype, enc, "Embedded" + (" subset" if "+" in basefont else "") if embedded else "Not embedded")
    return sorted(seen.values())


class PropertiesDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        s = tab.session
        doc = s.doc
        self.setWindowTitle("Document Properties")
        self.resize(560, 480)
        tabs = QTabWidget(self)

        # Description
        desc = QWidget()
        form = QFormLayout(desc)
        md = doc.metadata or {}
        self.fields = {}
        for key, label in (("title", "Title"), ("author", "Author"), ("subject", "Subject"), ("keywords", "Keywords")):
            e = QLineEdit(md.get(key) or "")
            self.fields[key] = e
            form.addRow(label + ":", e)
        path = s.source_path or "(not saved)"
        size = os.path.getsize(s.source_path) if s.source_path and os.path.exists(s.source_path) else os.path.getsize(s.work)
        first = doc[0].rect if doc.page_count else pymupdf.Rect()
        for label, val in (
            ("File", path),
            ("File size", f"{size / 1024:,.1f} KB ({size:,} bytes)"),
            ("PDF version", md.get("format", "")),
            ("Pages", str(doc.page_count)),
            ("Page size", f"{first.width / 72:.2f} × {first.height / 72:.2f} in ({first.width:.0f} × {first.height:.0f} pt)"),
            ("Producer", md.get("producer", "")),
            ("Creator", md.get("creator", "")),
            ("Created", _fmt_date(md.get("creationDate", ""))),
            ("Modified", _fmt_date(md.get("modDate", ""))),
        ):
            lbl = QLabel(val)
            lbl.setWordWrap(True)
            form.addRow(label + ":", lbl)
        tabs.addTab(desc, "Description")

        # Security
        sec = QWidget()
        sl = QFormLayout(sec)
        enc = md.get("encryption")
        sl.addRow("Security method:", QLabel(enc or "No security"))
        if enc:
            level = {2: "user password", 4: "owner password"}.get(s.auth_level, "no password")
            sl.addRow("Opened with:", QLabel(level))
        for bit, text in PERMS:
            sl.addRow(text + ":", QLabel("Allowed" if s.can(bit) else "Not allowed"))
        tabs.addTab(sec, "Security")

        # Fonts
        fonts = QWidget()
        fl = QVBoxLayout(fonts)
        self.font_tree = QTreeWidget()
        self.font_tree.setHeaderLabels(["Font", "Type", "Encoding", "Embedding"])
        load = QPushButton("List Fonts")
        load.clicked.connect(self._load_fonts)
        fl.addWidget(load)
        fl.addWidget(self.font_tree)
        tabs.addTab(fonts, "Fonts")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(bb)
        if not s.can(pymupdf.PDF_PERM_MODIFY):
            for e in self.fields.values():
                e.setReadOnly(True)

    def _load_fonts(self) -> None:
        rows = self.win.run_long("Collecting fonts…", lambda p: collect_fonts(self.tab.session.doc, p))
        self.font_tree.clear()
        for r in rows or []:
            self.font_tree.addTopLevelItem(QTreeWidgetItem(list(r)))
        for c in range(4):
            self.font_tree.resizeColumnToContents(c)

    def accept(self) -> None:
        doc = self.tab.session.doc
        md = dict(doc.metadata or {})
        new = {k: e.text() for k, e in self.fields.items()}
        if any((md.get(k) or "") != v for k, v in new.items()):
            def fn(d):
                m = {k: v for k, v in (d.metadata or {}).items() if k in (
                    "title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate", "trapped")}
                m.update(new)
                d.set_metadata(m)
                return ChangeSet(pages=frozenset())

            self.win.run_command("Edit Properties", fn, session=self.tab.session)
        super().accept()
