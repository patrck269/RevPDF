"""Bookmarks panel: outline tree from get_toc(simple=False); click navigates."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from revpdf.ui.panels.base import TabPanel

ENTRY_ROLE = Qt.ItemDataRole.UserRole


def build_tree(tree: QTreeWidget, toc: list) -> None:
    tree.clear()
    parents: list[QTreeWidgetItem | None] = [None]
    for entry in toc:
        lvl, title, page = entry[0], entry[1], entry[2]
        dest = entry[3] if len(entry) > 3 else {}
        while len(parents) > lvl:
            parents.pop()
        while len(parents) < lvl:
            parents.append(parents[-1])
        parent = parents[-1]
        item = QTreeWidgetItem([title])
        item.setData(0, ENTRY_ROLE, {"page": page, "dest": dict(dest) if isinstance(dest, dict) else {}})
        if isinstance(dest, dict):
            f = item.font(0)
            f.setBold(bool(dest.get("bold")))
            f.setItalic(bool(dest.get("italic")))
            item.setFont(0, f)
            col = dest.get("color")
            if col:
                item.setForeground(0, QBrush(QColor.fromRgbF(*col[:3])))
        (parent.addChild(item) if parent is not None else tree.addTopLevelItem(item))
        parents.append(item)
        item.setExpanded(not (isinstance(dest, dict) and dest.get("collapse")))


class BookmarksPanel(TabPanel):
    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.addWidget(self.tree)
        self.tree.itemClicked.connect(self._clicked)

    def on_tab(self, tab) -> None:
        self.reload()

    def on_changed(self, cs) -> None:
        if cs.toc or cs.pages is None:
            self.reload()

    def reload(self) -> None:
        if self.session is None:
            self.tree.clear()
            return
        build_tree(self.tree, self.session.doc.get_toc(simple=False))

    def _clicked(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        data = item.data(0, ENTRY_ROLE) or {}
        page = data.get("page", 0)
        if self.view is None or page < 1:
            return
        to = data.get("dest", {}).get("to")
        pt = pymupdf.Point(to) if to is not None else None
        self.view.goto(page - 1, pt)
