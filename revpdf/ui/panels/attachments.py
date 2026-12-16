"""Attachments panel: document-level embedded files (add, save as, open, delete)."""
from __future__ import annotations

import os
import tempfile

import pymupdf
from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QMessageBox, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from revpdf.core.ops import attachments as att_ops
from revpdf.ui import icons
from revpdf.ui.panels.base import TabPanel

NAME_ROLE = Qt.ItemDataRole.UserRole


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


class AttachmentsPanel(TabPanel):
    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["Name", "Size", "Description"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.itemDoubleClicked.connect(lambda *_a: self.open_selected())
        self.tree.currentItemChanged.connect(lambda *_a: self._sync())
        self.bar = QToolBar(self)
        self.bar.setIconSize(QSize(16, 16))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        lay.addWidget(self.tree)

        def act(text, icon_name, fn):
            a = QAction(icons.icon(icon_name), text, self)
            a.triggered.connect(lambda _c=False: fn())
            self.bar.addAction(a)
            return a

        self.a_add = act("Add Attachment…", "paperclip", self.add_dialog)
        self.a_save = act("Save Attachment As…", "save", self.save_selected)
        self.a_open = act("Open Attachment", "external-link", self.open_selected)
        self.a_delete = act("Delete Attachment", "trash-2", self.delete_selected)
        self._sync()

    def on_tab(self, tab) -> None:
        self.reload()

    def on_changed(self, cs) -> None:
        self.reload()

    def reload(self) -> None:
        self.tree.clear()
        if self.session is not None:
            for info in att_ops.list(self.session.doc):
                name = info.get("name", "")
                item = QTreeWidgetItem([info.get("ufilename") or info.get("filename") or name,
                                        _size(int(info.get("size", info.get("length", 0)) or 0)), info.get("desc", "")])
                item.setData(0, NAME_ROLE, name)
                item.setIcon(0, icons.icon("paperclip"))
                self.tree.addTopLevelItem(item)
            self.tree.resizeColumnToContents(0)
        self._sync()

    def _can_modify(self) -> bool:
        return self.session is not None and self.session.can(pymupdf.PDF_PERM_MODIFY)

    def _sync(self) -> None:
        has = self.tree.currentItem() is not None
        self.a_add.setEnabled(self._can_modify())
        self.a_delete.setEnabled(has and self._can_modify())
        self.a_save.setEnabled(has)
        self.a_open.setEnabled(has)

    def selected_name(self) -> str | None:
        item = self.tree.currentItem()
        return item.data(0, NAME_ROLE) if item is not None else None

    # operations ---------------------------------------------------------------
    def add(self, path: str) -> bool:
        if self.session is None:
            return False
        return self.win.run_command("Attach File", lambda doc: att_ops.add(doc, path), session=self.session)

    def add_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach Files")
        for p in paths:
            self.add(p)

    def delete_selected(self) -> bool:
        name = self.selected_name()
        if name is None or self.session is None:
            return False
        return self.win.run_command("Delete Attachment", lambda doc: att_ops.delete(doc, name), session=self.session)

    def save_selected(self, path: str | None = None) -> bool:
        name = self.selected_name()
        if name is None:
            return False
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save Attachment As", self.tree.currentItem().text(0))
            if not path:
                return False
        with open(path, "wb") as f:
            f.write(att_ops.get(self.session.doc, name))
        self.win.status(f"Saved {os.path.basename(path)}")
        return True

    def open_selected(self) -> None:
        name = self.selected_name()
        if name is None:
            return
        fname = os.path.basename(self.tree.currentItem().text(0)) or "attachment"
        if QMessageBox.question(self, "Open Attachment",
                                f"Open '{fname}'? Attachments can contain harmful content; open it only if you "
                                "trust the source.") != QMessageBox.StandardButton.Yes:
            return
        path = os.path.join(tempfile.mkdtemp(prefix="revpdf-att-"), fname)
        with open(path, "wb") as f:
            f.write(att_ops.get(self.session.doc, name))
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
