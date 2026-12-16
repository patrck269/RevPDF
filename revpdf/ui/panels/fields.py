"""Fields panel: form fields by page; click navigates/selects, F2 or double-click renames."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QMenu, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from revpdf.core.ops import forms, formjs
from revpdf.ui import icons
from revpdf.ui.panels.base import TabPanel
from revpdf.ui.tools.form_fill import cached_fields

KIND_ICONS = {
    "text": "text-cursor-input", "checkbox": "square-check", "radio": "circle-dot", "combo": "square-chevron-down",
    "list": "list", "button": "rectangle-ellipsis", "signature": "signature",
}
ROLE = Qt.ItemDataRole.UserRole


class FieldsPanel(TabPanel):
    emptiness_changed = Signal(bool)

    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                  | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemChanged.connect(self._renamed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tree)
        self._loading = False

    def on_tab(self, tab) -> None:
        self.reload()

    def on_changed(self, cs) -> None:
        if cs.fields or cs.pages is None:
            self.reload()

    def reload(self) -> None:
        self._loading = True
        self.tree.clear()
        view = self.view
        if view is not None:
            doc = view.doc
            for pno in formjs.pages_with_annots(doc):
                fields = cached_fields(view, pno)
                if not fields:
                    continue
                label = doc[pno].get_label() or str(pno + 1)
                top = QTreeWidgetItem([f"Page {label}"])
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                for f in fields:
                    it = QTreeWidgetItem([f.name])
                    it.setIcon(0, icons.icon(KIND_ICONS[f.kind]))
                    it.setToolTip(0, f"{forms.KIND_LABELS[f.kind]}" + (f" — {f.label}" if f.label else ""))
                    it.setData(0, ROLE, (f.pno, f.xref))
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
                    top.addChild(it)
                self.tree.addTopLevelItem(top)
                top.setExpanded(True)
        self._loading = False
        self.emptiness_changed.emit(self.tree.topLevelItemCount() == 0)

    def _field(self, item) -> forms.FieldInfo | None:
        key = item.data(0, ROLE) if item is not None else None
        if key is None or self.view is None:
            return None
        pno, xref = key
        if pno >= self.view.page_count():
            return None
        return next((f for f in cached_fields(self.view, pno) if f.xref == xref), None)

    def _clicked(self, item, _col=0) -> None:
        f = self._field(item)
        if f is None:
            return
        self.view.goto(f.pno, f.rect.tl)
        tool = self.win.current_tool()
        if hasattr(tool, "select") and getattr(tool, "edits_forms", False):
            tool.select(f.pno, f.xref)

    def _renamed(self, item, _col=0) -> None:
        if self._loading:
            return
        f = self._field(item)
        if f is None:
            return
        name = item.text(0).strip()
        if not name or name == f.name:
            self._loading = True
            item.setText(0, f.name)
            self._loading = False
            return
        if not self.win.run_command("Rename Field", lambda d: forms.rename_field(d, f.pno, f.xref, name),
                                    session=self.session):
            self.reload()

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        f = self._field(item)
        if f is None:
            return
        from revpdf.ui.tools.form_tools import show_field_properties

        menu = QMenu(self)
        menu.addAction("Rename", lambda: self.tree.editItem(item, 0))
        menu.addAction("Properties…", lambda: show_field_properties(self.win, self.view, f.pno, f.xref))
        menu.addAction("Delete", lambda: self.win.run_command(
            "Delete Field", lambda d: forms.delete_field(d, f.pno, f.xref), session=self.session))
        menu.exec(self.tree.viewport().mapToGlobal(pos))
