"""Layers panel: optional content visibility (view state, not saved)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout

from revpdf.ui.panels.base import TabPanel


class LayersPanel(TabPanel):
    emptiness_changed = Signal(bool)

    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.list = QListWidget(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list)
        self._loading = False
        self.list.itemChanged.connect(self._toggled)

    def on_tab(self, tab) -> None:
        self.reload()

    def on_changed(self, cs) -> None:
        if cs.pages is None:
            self.reload()

    def reload(self) -> None:
        self._loading = True
        self.list.clear()
        configs = self.session.doc.layer_ui_configs() if self.session is not None else []
        for cfg in configs:
            it = QListWidgetItem("    " * cfg.get("depth", 0) + cfg["text"])
            it.setData(Qt.ItemDataRole.UserRole, cfg["number"])
            if cfg.get("type") in ("checkbox", "radiobox"):
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if cfg.get("on") else Qt.CheckState.Unchecked)
            if cfg.get("locked"):
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.list.addItem(it)
        self._loading = False
        self.emptiness_changed.emit(not configs)

    def _toggled(self, item: QListWidgetItem) -> None:
        if self._loading or self.session is None:
            return
        number = item.data(Qt.ItemDataRole.UserRole)
        on = item.checkState() == Qt.CheckState.Checked
        s = self.session
        s.doc.set_layer_ui_config(number, action=0 if on else 2)
        s.layer_states[number] = on
        s.refresh_view()
