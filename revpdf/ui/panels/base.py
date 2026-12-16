"""Base for dock panels that follow the current document tab."""
from __future__ import annotations

from PySide6.QtWidgets import QWidget

from revpdf.core.session import ChangeSet


class TabPanel(QWidget):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.tab = None
        win.tab_changed.connect(self._set_tab)

    @property
    def session(self):
        return self.tab.session if self.tab is not None else None

    @property
    def view(self):
        return self.tab.view if self.tab is not None else None

    def _set_tab(self, tab) -> None:
        if self.tab is not None:
            try:
                self.tab.session.changed.disconnect(self._on_changed)
            except (RuntimeError, TypeError):
                pass
            try:
                self.tab.view.page_changed.disconnect(self.on_page_changed)
            except (RuntimeError, TypeError):
                pass
        self.tab = tab
        if tab is not None:
            tab.session.changed.connect(self._on_changed)
            tab.view.page_changed.connect(self.on_page_changed)
        self.on_tab(tab)

    def _on_changed(self, cs: ChangeSet) -> None:
        self.on_changed(cs)

    # overridables ------------------------------------------------------------
    def on_tab(self, tab) -> None:
        pass

    def on_changed(self, cs: ChangeSet) -> None:
        pass

    def on_page_changed(self, pno: int) -> None:
        pass
