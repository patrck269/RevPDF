"""Comments panel: every comment grouped by page; filter, navigate, edit contents, delete."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLineEdit, QMenu,
                               QPlainTextEdit, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from revpdf.core.ops import annots
from revpdf.core.session import ChangeSet, CommandError
from revpdf.ui import icons
from revpdf.ui.panels.base import TabPanel

KEY_ROLE = Qt.ItemDataRole.UserRole          # (pno, xref) on comment rows, pno on page rows
CONTENTS_ROLE = Qt.ItemDataRole.UserRole + 1
TYPE_ROLE = Qt.ItemDataRole.UserRole + 2
PAGES_PER_TICK = 20

TYPE_NAMES = {
    "Text": "Note", "FreeText": "Text box", "Highlight": "Highlight", "Underline": "Underline",
    "StrikeOut": "Strikethrough", "Squiggly": "Squiggly", "Square": "Rectangle", "Circle": "Ellipse",
    "Line": "Line", "PolyLine": "Polyline", "Polygon": "Polygon", "Ink": "Drawing", "Stamp": "Stamp",
    "Caret": "Insert text", "FileAttachment": "Attachment", "Redact": "Redaction", "Sound": "Sound",
}
TYPE_ICONS = {
    "Text": "sticky-note", "FreeText": "type", "Highlight": "highlighter", "Underline": "underline",
    "StrikeOut": "strikethrough", "Squiggly": "waves", "Square": "square", "Circle": "circle", "Line": "minus",
    "PolyLine": "spline", "Polygon": "pentagon", "Ink": "pencil", "Stamp": "stamp", "Caret": "chevron-up",
    "FileAttachment": "paperclip",
}


def type_name(t: str) -> str:
    return TYPE_NAMES.get(t, t)


def format_pdf_date(d: str) -> str:
    """'D:20261216133136-04'00'' -> '2026-12-16 13:31'."""
    s = d[2:] if d.startswith("D:") else d
    if len(s) < 8 or not s[:8].isdigit():
        return ""
    out = f"{s[0:4]}-{s[4:6]}-{s[6:8]}"
    if len(s) >= 12 and s[8:12].isdigit():
        out += f" {s[8:10]}:{s[10:12]}"
    return out


class _ContentsDelegate(QStyledItemDelegate):
    """Multi-line editor for a comment's full contents; committing runs a command."""

    def __init__(self, panel):
        super().__init__(panel.tree)
        self.panel = panel

    def createEditor(self, parent, option, index):
        if index.column() != 0 or index.data(CONTENTS_ROLE) is None:
            return None
        ed = QPlainTextEdit(parent)
        ed.setTabChangesFocus(True)
        return ed

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data(CONTENTS_ROLE) or "")

    def setModelData(self, editor, model, index):
        key = index.data(KEY_ROLE)
        text = editor.toPlainText()
        if key is not None and text != (index.data(CONTENTS_ROLE) or ""):
            QTimer.singleShot(0, lambda: self.panel.set_contents(key[0], key[1], text))

    def updateEditorGeometry(self, editor, option, index):
        r = option.rect
        r.setHeight(max(r.height() * 4, 80))
        editor.setGeometry(r)


class CommentsPanel(TabPanel):
    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText("Filter comments")
        self.filter.setClearButtonEnabled(True)
        self.types = QComboBox(self)
        self.types.addItem("All types", "")
        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Comment", "Author", "Date"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setStretchLastSection(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                  | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.setItemDelegateForColumn(0, _ContentsDelegate(self))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.filter, 1)
        top.addWidget(self.types)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.tree, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._scan_some)
        self._next = 0
        self._keep: tuple[int, int] | None = None
        self.filter.textChanged.connect(self.apply_filter)
        self.types.currentIndexChanged.connect(self.apply_filter)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        sc = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.tree)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.delete_selected)

    # ------------------------------------------------------------------ lifecycle
    def on_tab(self, tab) -> None:
        self.rebuild()

    def on_changed(self, cs: ChangeSet) -> None:
        if cs.annots or cs.pages is None:
            self.rebuild()

    def rebuild(self) -> None:
        cur = self.tree.currentItem()
        key = cur.data(0, KEY_ROLE) if cur is not None else None
        if isinstance(key, tuple):
            self._keep = key
        self.tree.clear()
        self._next = 0
        if self.session is None or self.session.doc is None:
            self._timer.stop()
            return
        self._timer.start()

    @property
    def scanning(self) -> bool:
        return self._timer.isActive()

    def drain(self) -> None:
        while self._timer.isActive():
            self._scan_some()

    def _scan_some(self) -> None:
        if self.session is None or self.session.doc is None:
            self._timer.stop()
            return
        doc = self.session.doc
        end = min(self._next + PAGES_PER_TICK, doc.page_count)
        for pno in range(self._next, end):
            infos = annots.list_annots(doc, pno)
            if infos:
                self._add_page(doc, pno, infos)
        self._next = end
        if end >= doc.page_count:
            self._timer.stop()
            if self._keep is not None:
                self._restore(self._keep)
                self._keep = None

    def _add_page(self, doc, pno: int, infos) -> None:
        label = doc[pno].get_label() or str(pno + 1)
        page_item = QTreeWidgetItem([f"Page {label}"])
        page_item.setData(0, KEY_ROLE, pno)
        page_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        f = page_item.font(0)
        f.setBold(True)
        page_item.setFont(0, f)
        for info in infos:
            first = info.contents.strip().splitlines()[0] if info.contents.strip() else type_name(info.type)
            it = QTreeWidgetItem([first, info.author, format_pdf_date(info.mod_date)])
            it.setData(0, KEY_ROLE, (pno, info.xref))
            it.setData(0, CONTENTS_ROLE, info.contents)
            it.setData(0, TYPE_ROLE, info.type)
            it.setToolTip(0, f"{type_name(info.type)}\n{info.contents}" if info.contents else type_name(info.type))
            ic = TYPE_ICONS.get(info.type)
            if ic:
                it.setIcon(0, icons.icon(ic))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            page_item.addChild(it)
            if self.types.findData(info.type) < 0:
                self.types.blockSignals(True)
                self.types.addItem(type_name(info.type), info.type)
                self.types.blockSignals(False)
        self.tree.addTopLevelItem(page_item)
        page_item.setExpanded(True)
        self._filter_page(page_item)

    def _restore(self, key: tuple[int, int]) -> None:
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            for j in range(p.childCount()):
                c = p.child(j)
                if c.data(0, KEY_ROLE) == key:
                    self.tree.setCurrentItem(c)
                    return

    # ------------------------------------------------------------------ filtering
    def _filter_page(self, page_item: QTreeWidgetItem) -> None:
        text = self.filter.text().strip().lower()
        kind = self.types.currentData() or ""
        visible = 0
        for j in range(page_item.childCount()):
            c = page_item.child(j)
            ok = (not kind or c.data(0, TYPE_ROLE) == kind) and (
                not text or text in (c.data(0, CONTENTS_ROLE) or "").lower() or text in c.text(1).lower()
                or text in type_name(c.data(0, TYPE_ROLE)).lower())
            c.setHidden(not ok)
            visible += ok
        page_item.setHidden(visible == 0)

    def apply_filter(self, *_args) -> None:
        for i in range(self.tree.topLevelItemCount()):
            self._filter_page(self.tree.topLevelItem(i))

    def comment_keys(self, visible_only: bool = True) -> list[tuple[int, int]]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            for j in range(p.childCount()):
                c = p.child(j)
                if not (visible_only and c.isHidden()):
                    out.append(c.data(0, KEY_ROLE))
        return out

    # ------------------------------------------------------------------ actions
    def _can(self) -> bool:
        return self.session is not None and self.session.can(pymupdf.PDF_PERM_ANNOTATE)

    def _clicked(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        key = item.data(0, KEY_ROLE)
        if self.view is None or key is None:
            return
        if isinstance(key, int):
            self.view.goto(key)
            return
        pno, xref = key
        try:
            info = annots.get_annot(self.session.doc, pno, xref)
        except CommandError:  # stale row: the panel rebuilds on the next change
            return
        self.view.goto(pno, info.rect.tl)
        from revpdf.ui.tools.select_object import select_annot

        select_annot(self.win, pno, xref)

    def set_contents(self, pno: int, xref: int, text: str) -> None:
        if not self._can():
            return
        self.win.run_command("Edit Comment", lambda d: annots.update_annot(d, pno, xref, contents=text),
                             session=self.session)

    def selected_keys(self) -> list[tuple[int, int]]:
        keys = []
        for it in self.tree.selectedItems():
            key = it.data(0, KEY_ROLE)
            if isinstance(key, tuple):
                keys.append(key)
        return keys

    def delete_selected(self) -> None:
        keys = self.selected_keys()
        if not keys or not self._can():
            return

        def fn(doc):
            for pno, xref in keys:
                annots.delete_annot(doc, pno, xref)
            return ChangeSet(pages=frozenset(p for p, _x in keys), annots=True)

        self.win.run_command("Delete Comment" if len(keys) == 1 else "Delete Comments", fn, session=self.session)

    def _context_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item is None or not isinstance(item.data(0, KEY_ROLE), tuple):
            return
        if not item.isSelected():
            self.tree.setCurrentItem(item)
        pno, xref = item.data(0, KEY_ROLE)
        can = self._can()
        menu = QMenu(self.tree)
        a = QAction("Edit Text", menu)
        a.setEnabled(can)
        a.triggered.connect(lambda: self.tree.editItem(item, 0))
        menu.addAction(a)

        def props():
            from revpdf.ui.dialogs.annot_properties import edit_annot_properties

            edit_annot_properties(self.win, self.view, pno, xref)

        a = QAction("Properties…", menu)
        a.setEnabled(can)
        a.triggered.connect(props)
        menu.addAction(a)
        a = QAction("Delete", menu)
        a.setEnabled(can)
        a.triggered.connect(self.delete_selected)
        menu.addAction(a)
        menu.exec(self.tree.viewport().mapToGlobal(pos))
