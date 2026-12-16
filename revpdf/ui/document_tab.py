"""One open document: session + page view (+ optional alternate central widgets)."""
from __future__ import annotations

from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from revpdf.core.session import DocumentSession
from revpdf.ui.viewer.find_bar import FindBar
from revpdf.ui.viewer.view import PdfView


class DocumentTab(QWidget):
    def __init__(self, session: DocumentSession, win=None, parent=None):
        super().__init__(parent)
        self.session = session
        self.win = win
        self.view = PdfView(session, self)
        if win is not None:
            self.view.overlay_painters = win.overlay_painters
        self.find_bar = FindBar(self.view, self)
        self.find_bar.hide()
        self.stack = QStackedWidget(self)
        self.stack.addWidget(self.view)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.find_bar)
        lay.addWidget(self.stack, 1)
        self.extras: dict[str, object] = {}  # per-tab state owned by features

    def show_view(self) -> None:
        self.stack.setCurrentWidget(self.view)

    def close_session(self) -> None:
        self.view.shutdown()
        self.find_bar.close_bar()
        self.session.close()
