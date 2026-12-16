"""Find bar (Ctrl+F): incremental page-by-page search in timer slices."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from revpdf.ui.icons import icon


def _is_whole_word(words, rect: pymupdf.Rect) -> bool:
    inside = [pymupdf.Rect(w[:4]) for w in words if pymupdf.Rect(w[:4]).intersects(rect)
              and (pymupdf.Rect(w[:4]) & rect).width > 0.5 * pymupdf.Rect(w[:4]).width]
    if not inside:
        return False
    u = pymupdf.Rect(inside[0])
    for r in inside[1:]:
        u |= r
    return abs(u.x0 - rect.x0) < 1.5 and abs(u.x1 - rect.x1) < 1.5


def search_page(page: pymupdf.Page, text: str, case: bool, whole: bool) -> list[pymupdf.Quad]:
    hits = page.search_for(text, quads=True)
    if not hits:
        return []
    words = page.get_text("words") if whole else None
    out = []
    for q in hits:
        r = q.rect
        if case and text not in page.get_textbox(r + (-0.5, -0.5, 0.5, 0.5)):
            continue
        if whole and not _is_whole_word(words, r):
            continue
        out.append(q)
    return out


class FindBar(QWidget):
    closed = Signal()

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Find in document")
        self.edit.setClearButtonEnabled(True)
        self.case = QCheckBox("Match case", self)
        self.whole = QCheckBox("Whole words", self)
        self.prev_btn = QToolButton(self)
        self.prev_btn.setIcon(icon("chevron-up"))
        self.prev_btn.setToolTip("Previous (Shift+Enter)")
        self.next_btn = QToolButton(self)
        self.next_btn.setIcon(icon("chevron-down"))
        self.next_btn.setToolTip("Next (Enter, F3)")
        self.status = QLabel("", self)
        close = QToolButton(self)
        close.setIcon(icon("x"))
        close.setAutoRaise(True)
        for w in (self.edit, self.case, self.whole, self.prev_btn, self.next_btn, self.status):
            lay.addWidget(w)
        lay.addStretch(1)
        lay.addWidget(close)
        self.hits: list[tuple[int, int]] = []
        self.index = -1
        self._order: list[int] = []
        self._cursor = 0
        self._query = ("", False, False)
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._step)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self.start_search)
        self.edit.textChanged.connect(lambda _: self._debounce.start())
        self.case.toggled.connect(lambda _: self.start_search())
        self.whole.toggled.connect(lambda _: self.start_search())
        self.edit.returnPressed.connect(self._on_return)
        self.prev_btn.clicked.connect(self.prev)
        self.next_btn.clicked.connect(self.next)
        close.clicked.connect(self.close_bar)
        view.session.changed.connect(lambda _cs: self.isVisible() and self.start_search())

    def _on_return(self) -> None:
        from PySide6.QtWidgets import QApplication

        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.prev()
        else:
            self.next()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(ev)

    def open_bar(self, text: str | None = None) -> None:
        self.show()
        if text:
            self.edit.setText(text)
        self.edit.setFocus()
        self.edit.selectAll()

    def close_bar(self) -> None:
        self._timer.stop()
        self.view.search_hits = {}
        self.view.current_hit = None
        self.view.viewport().update()
        self.hide()
        self.view.setFocus()
        self.closed.emit()

    def start_search(self) -> None:
        self._debounce.stop()
        self._timer.stop()
        self.hits = []
        self.index = -1
        self.view.search_hits = {}
        self.view.current_hit = None
        text = self.edit.text()
        self._query = (text, self.case.isChecked(), self.whole.isChecked())
        n = self.view.page_count()
        start = self.view.current_page
        self._order = [(start + i) % n for i in range(n)] if n else []
        self._cursor = 0
        if text.strip():
            self._timer.start()
        self._update_status()
        self.view.viewport().update()

    def _step(self) -> None:
        if self._cursor >= len(self._order):
            self._timer.stop()
            self._update_status()
            return
        pno = self._order[self._cursor]
        self._cursor += 1
        text, case, whole = self._query
        quads = search_page(self.view.doc[pno], text, case, whole)
        if quads:
            self.view.search_hits[pno] = quads
            self.hits = sorted(self.hits + [(pno, i) for i in range(len(quads))])
            if self.index < 0:
                self._select(self.hits.index((pno, 0)))
            else:
                cur = self.view.current_hit
                self.index = self.hits.index(cur) if cur in self.hits else 0
            self.view.viewport().update()
        self._update_status()

    def finish(self) -> None:
        """Run the remaining search synchronously (tests)."""
        while self._timer.isActive():
            self._step()

    @property
    def searching(self) -> bool:
        return self._timer.isActive()

    def _select(self, idx: int) -> None:
        if not self.hits:
            return
        self.index = idx % len(self.hits)
        pno, i = self.hits[self.index]
        self.view.current_hit = (pno, i)
        q = self.view.search_hits[pno][i]
        r = self.view.pdf_rect_to_view(pno, q.rect)
        if not self.view.viewport().rect().contains(r.toRect()):
            self.view.goto(pno)
            r = self.view.pdf_rect_to_view(pno, q.rect)
            if not self.view.viewport().rect().contains(r.toRect()):
                self.view.centerOn(self.view.mapToScene(r.center().toPoint()))
        self.view.viewport().update()
        self._update_status()

    def next(self) -> None:
        if self._query[0] != self.edit.text() or (not self.hits and not self.searching):
            self.start_search()
            return
        self._select(self.index + 1)

    def prev(self) -> None:
        if self._query[0] != self.edit.text():
            self.start_search()
            return
        self._select(self.index - 1)

    def _update_status(self) -> None:
        if not self._query[0].strip():
            self.status.setText("")
        elif not self.hits:
            self.status.setText("Searching…" if self.searching else "No matches")
        else:
            more = "+" if self.searching else ""
            self.status.setText(f"{self.index + 1} of {len(self.hits)}{more}")
