"""Bookmarks panel: outline tree from get_toc(simple=False); click navigates; editing = one set_toc command each."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
)

from revpdf.core.ops import toc as toc_ops
from revpdf.ui import icons
from revpdf.ui.panels.base import TabPanel

ENTRY_ROLE = Qt.ItemDataRole.UserRole
UNTITLED = "Untitled"


def build_tree(tree: QTreeWidget, toc: list, editable: bool = False) -> None:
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
        if editable:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsDragEnabled
                          | Qt.ItemFlag.ItemIsDropEnabled)
        item.setData(0, ENTRY_ROLE, {"page": page, "dest": dict(dest) if isinstance(dest, dict) else {}})
        _style(item)
        (parent.addChild(item) if parent is not None else tree.addTopLevelItem(item))
        parents.append(item)
        item.setExpanded(not (isinstance(dest, dict) and dest.get("collapse")))


def _style(item: QTreeWidgetItem) -> None:
    dest = (item.data(0, ENTRY_ROLE) or {}).get("dest", {})
    f = item.font(0)
    f.setBold(bool(dest.get("bold")))
    f.setItalic(bool(dest.get("italic")))
    item.setFont(0, f)
    col = dest.get("color")
    item.setForeground(0, QBrush(QColor.fromRgbF(*col[:3])) if col else QBrush())


def tree_entries(tree: QTreeWidget) -> list:
    """Tree -> set_toc entries [lvl, title, page, dest] in depth-first order."""
    out: list = []

    def walk(item: QTreeWidgetItem, lvl: int) -> None:
        data = item.data(0, ENTRY_ROLE) or {}
        dest = {k: v for k, v in data.get("dest", {}).items() if k != "xref"}
        dest["collapse"] = item.childCount() > 0 and not item.isExpanded()
        out.append([lvl, item.text(0) or UNTITLED, data.get("page", -1), dest])
        for i in range(item.childCount()):
            walk(item.child(i), lvl + 1)

    for i in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(i), 1)
    return out


class _Tree(QTreeWidget):
    moved = Signal()
    delete_pressed = Signal()

    def event(self, ev):
        # keep Del for the tree instead of window-wide shortcuts (e.g. Delete Pages)
        if ev.type() == QEvent.Type.ShortcutOverride and ev.key() == Qt.Key.Key_Delete and self.state() != \
                QAbstractItemView.State.EditingState:
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Delete and self.state() != QAbstractItemView.State.EditingState:
            self.delete_pressed.emit()
            return
        super().keyPressEvent(ev)

    def dropEvent(self, ev):
        super().dropEvent(ev)
        self.moved.emit()


class BookmarksPanel(TabPanel):
    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.tree = _Tree(self)
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed
                                  | QAbstractItemView.EditTrigger.SelectedClicked)
        self.bar = QToolBar(self)
        self.bar.setIconSize(QSize(16, 16))
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(0)
        self.layout_.addWidget(self.bar)
        self.layout_.addWidget(self.tree)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemChanged.connect(self._renamed)
        self.tree.moved.connect(lambda: self.commit("Move Bookmark"))
        self.tree.delete_pressed.connect(self.delete)
        self.tree.currentItemChanged.connect(lambda *_a: self._sync())
        self._loading = False
        self._focus_index: int | None = None

        def act(text, icon_name, fn, checkable=False):
            a = QAction(icons.icon(icon_name), text, self)
            a.setCheckable(checkable)
            a.triggered.connect(lambda _c=False: fn())
            self.bar.addAction(a)
            return a

        self.a_new = act("New Bookmark", "bookmark-plus", self.new_bookmark)
        self.a_rename = act("Rename (F2)", "pencil", self.rename)
        self.a_delete = act("Delete (Del)", "trash-2", self.delete)
        self.a_dest = act("Set Destination to Current View", "map-pin", self.set_destination)
        self.bar.addSeparator()
        self.a_bold = act("Bold", "bold", lambda: self.toggle_style("bold"), checkable=True)
        self.a_italic = act("Italic", "italic", lambda: self.toggle_style("italic"), checkable=True)
        self.a_color = act("Color…", "palette", self.pick_color)
        self._sync()

    # loading --------------------------------------------------------------------
    def on_tab(self, tab) -> None:
        self.reload()

    def on_changed(self, cs) -> None:
        if cs.toc or cs.pages is None:
            self.reload()

    def reload(self) -> None:
        self._loading = True
        try:
            if self.session is None:
                self.tree.clear()
            else:
                build_tree(self.tree, self.session.doc.get_toc(simple=False), editable=self._can_edit())
        finally:
            self._loading = False
        if self._focus_index is not None:
            item = self._item_at(self._focus_index)
            self._focus_index = None
            if item is not None:
                self.tree.setCurrentItem(item)
        self._sync()

    def _can_edit(self) -> bool:
        return self.session is not None and self.session.can(pymupdf.PDF_PERM_MODIFY)

    def _sync(self) -> None:
        editable = self._can_edit()
        item = self.tree.currentItem()
        self.a_new.setEnabled(editable)
        for a in (self.a_rename, self.a_delete, self.a_dest, self.a_bold, self.a_italic, self.a_color):
            a.setEnabled(editable and item is not None)
        dest = (item.data(0, ENTRY_ROLE) or {}).get("dest", {}) if item is not None else {}
        self.a_bold.setChecked(bool(dest.get("bold")))
        self.a_italic.setChecked(bool(dest.get("italic")))
        self.tree.setDragEnabled(editable)

    def _item_at(self, index: int) -> QTreeWidgetItem | None:
        it = QTreeWidgetItemIterator(self.tree)
        i = 0
        while it.value() is not None:
            if i == index:
                return it.value()
            i += 1
            it += 1
        return None

    def _index_of(self, item: QTreeWidgetItem) -> int:
        it = QTreeWidgetItemIterator(self.tree)
        i = 0
        while it.value() is not None:
            if it.value() is item:
                return i
            i += 1
            it += 1
        return -1

    # navigation -----------------------------------------------------------------
    def _clicked(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        data = item.data(0, ENTRY_ROLE) or {}
        page = data.get("page", 0)
        if self.view is None or page < 1:
            return
        to = data.get("dest", {}).get("to")
        pt = pymupdf.Point(to) if to is not None else None
        self.view.goto(page - 1, pt)

    # editing --------------------------------------------------------------------
    def commit(self, label: str, focus: QTreeWidgetItem | None = None) -> bool:
        """Write the whole tree with one set_toc command."""
        if self.session is None:
            return False
        entries = tree_entries(self.tree)
        if focus is not None:
            self._focus_index = self._index_of(focus)
        ok = self.win.run_command(label, lambda doc: toc_ops.set_toc(doc, entries), session=self.session)
        if not ok:
            self._focus_index = None
            self.reload()
        return ok

    def current_view_dest(self) -> tuple[int, dict]:
        """(1-based page, dest) for the page shown at the top of the view and the view's top edge on it."""
        v = self.view
        pno = v.current_page
        vis = v.mapToScene(v.viewport().rect()).boundingRect()
        it = v.items_[pno]
        r = it.sceneBoundingRect()
        top = min(max(vis.top(), r.top()), r.bottom())
        left = min(max(vis.left(), r.left()), r.right())
        to = v.scene_to_pdf(pno, pymupdf.Point(left, top))
        return pno + 1, {"kind": pymupdf.LINK_GOTO, "to": to, "zoom": 0.0}

    def _selection_title(self) -> str:
        tool = self.win.current_tool() if hasattr(self.win, "current_tool") else None
        sel = getattr(tool, "sel", None)
        text = ""
        if sel is not None and hasattr(sel, "text") and callable(sel.text) and self.view is not None:
            try:
                text = sel.text(self.view)
            except Exception:
                text = ""
        text = " ".join(text.split())
        return text[:120] if text else UNTITLED

    def new_bookmark(self, title: str | None = None) -> bool:
        if self.view is None:
            return False
        page, dest = self.current_view_dest()
        item = QTreeWidgetItem([title or self._selection_title()])
        item.setData(0, ENTRY_ROLE, {"page": page, "dest": dest})
        cur = self.tree.currentItem()
        self._loading = True
        if cur is None:
            self.tree.addTopLevelItem(item)
        elif cur.parent() is None:
            self.tree.insertTopLevelItem(self.tree.indexOfTopLevelItem(cur) + 1, item)
        else:
            cur.parent().insertChild(cur.parent().indexOfChild(cur) + 1, item)
        self._loading = False
        ok = self.commit("Add Bookmark", focus=item)
        if ok and title is None and self.tree.currentItem() is not None:
            self.tree.editItem(self.tree.currentItem(), 0)
        return ok

    def rename(self) -> None:
        item = self.tree.currentItem()
        if item is not None:
            self.tree.editItem(item, 0)

    def _renamed(self, item: QTreeWidgetItem, _col: int) -> None:
        if self._loading:
            return
        if not item.text(0).strip():
            self._loading = True
            item.setText(0, UNTITLED)
            self._loading = False
        self.commit("Rename Bookmark", focus=item)

    def delete(self) -> bool:
        item = self.tree.currentItem()
        if item is None:
            return False
        idx = self._index_of(item)
        self._loading = True
        (item.parent() or self.tree.invisibleRootItem()).removeChild(item)
        self._loading = False
        nxt = self._item_at(max(0, idx - 1)) if self.tree.topLevelItemCount() else None
        return self.commit("Delete Bookmark", focus=nxt)

    def set_destination(self) -> bool:
        item = self.tree.currentItem()
        if item is None or self.view is None:
            return False
        page, dest = self.current_view_dest()
        data = dict(item.data(0, ENTRY_ROLE) or {})
        old = dict(data.get("dest", {}))
        old.update(dest)
        for k in ("uri", "file", "page"):
            old.pop(k, None)
        data.update(page=page, dest=old)
        item.setData(0, ENTRY_ROLE, data)
        return self.commit("Set Bookmark Destination", focus=item)

    def _set_dest_key(self, key: str, value, label: str) -> bool:
        item = self.tree.currentItem()
        if item is None:
            return False
        data = dict(item.data(0, ENTRY_ROLE) or {})
        dest = dict(data.get("dest", {}))
        if value in (None, False):
            dest.pop(key, None)
        else:
            dest[key] = value
        data["dest"] = dest
        item.setData(0, ENTRY_ROLE, data)
        return self.commit(label, focus=item)

    def toggle_style(self, key: str) -> bool:
        item = self.tree.currentItem()
        if item is None:
            return False
        cur = bool((item.data(0, ENTRY_ROLE) or {}).get("dest", {}).get(key))
        return self._set_dest_key(key, not cur, "Bookmark Style")

    def set_color(self, rgb: tuple | None) -> bool:
        return self._set_dest_key("color", tuple(rgb) if rgb else None, "Bookmark Color")

    def pick_color(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        col = (item.data(0, ENTRY_ROLE) or {}).get("dest", {}).get("color")
        start = QColor.fromRgbF(*col[:3]) if col else QColor(0, 0, 0)
        c = QColorDialog.getColor(start, self, "Bookmark Color")
        if c.isValid():
            self.set_color((c.redF(), c.greenF(), c.blueF()))
