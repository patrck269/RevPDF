"""Thumbnails panel: lazily rendered page thumbnails; click navigates."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QAbstractListModel, QModelIndex, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QVBoxLayout

from revpdf.core.render import pixmap_to_qimage
from revpdf.ui.panels.base import TabPanel


def render_thumb(doc, pno: int, width: int) -> QPixmap:
    page = doc[pno]
    z = width / max(page.rect.width, 1)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
    return QPixmap.fromImage(pixmap_to_qimage(pix))


class ThumbModel(QAbstractListModel):
    """Shared by the Thumbnails panel and the Organize grid."""

    def __init__(self, session, width: int = 160, parent=None):
        super().__init__(parent)
        self.session = session
        self.width = width
        self._cache: dict[int, tuple[int, int, QPixmap]] = {}
        self._pending: list[int] = []
        self._labels: list[str] = []
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._render_one)
        self.reload()

    def set_width(self, w: int) -> None:
        self.width = w
        self.layoutAboutToBeChanged.emit()
        self.layoutChanged.emit()

    def reload(self) -> None:
        self.beginResetModel()
        doc = self.session.doc
        self._labels = []
        for i in range(doc.page_count):
            lbl = doc[i].get_label() if doc.page_count < 5000 else ""
            self._labels.append(lbl or str(i + 1))
        self._pending.clear()
        self.endResetModel()

    def refresh_pages(self, pages) -> None:
        for p in pages:
            if 0 <= p < self.rowCount():
                i = self.index(p)
                self.dataChanged.emit(i, i)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._labels)

    def _size(self, row: int) -> QSize:
        page_rect = self.session.doc[row].rect
        h = int(self.width * page_rect.height / max(page_rect.width, 1))
        return QSize(self.width, h)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        row = index.row()
        if role == Qt.ItemDataRole.DisplayRole:
            return self._labels[row] if row < len(self._labels) else ""
        if role == Qt.ItemDataRole.DecorationRole:
            rev = self.session.page_rev[row] if row < len(self.session.page_rev) else 0
            hit = self._cache.get(row)
            if hit and hit[0] == rev and hit[1] == self.width:
                return QIcon(hit[2])
            if row not in self._pending:
                self._pending.append(row)
                self._timer.start()
            if hit:
                return QIcon(hit[2])
            pm = QPixmap(self._size(row))
            pm.fill(QColor("white"))
            return QIcon(pm)
        if role == Qt.ItemDataRole.SizeHintRole:
            s = self._size(row)
            return QSize(s.width() + 16, s.height() + 28)
        if role == Qt.ItemDataRole.UserRole:
            return row
        return None

    def _render_one(self) -> None:
        if not self._pending:
            self._timer.stop()
            return
        if self.session.doc is None:
            self._pending.clear()
            self._timer.stop()
            return
        row = self._pending.pop(0)
        if row >= self.rowCount():
            return
        rev = self.session.page_rev[row] if row < len(self.session.page_rev) else 0
        self._cache[row] = (rev, self.width, render_thumb(self.session.doc, row, self.width))
        i = self.index(row)
        self.dataChanged.emit(i, i, [Qt.ItemDataRole.DecorationRole])

    def drain(self) -> None:
        while self._pending:
            self._render_one()


class ThumbnailsPanel(TabPanel):
    def __init__(self, win, parent=None):
        super().__init__(win, parent)
        self.list = QListView(self)
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.TopToBottom)
        self.list.setWrapping(False)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(False)
        self.list.setSpacing(6)
        self.list.setIconSize(QSize(160, 220))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list)
        self.model: ThumbModel | None = None
        self.list.clicked.connect(self._clicked)

    def on_tab(self, tab) -> None:
        old = self.model
        self.model = ThumbModel(tab.session, 160, self) if tab is not None else None
        self.list.setModel(self.model)
        if old is not None:
            old.deleteLater()
        if tab is not None:
            self.on_page_changed(tab.view.current_page)

    def on_changed(self, cs) -> None:
        if self.model is None:
            return
        if cs.pages is None or self.model.rowCount() != self.session.doc.page_count:
            self.model.reload()
        else:
            self.model.refresh_pages(cs.pages)

    def on_page_changed(self, pno: int) -> None:
        if self.model is not None and 0 <= pno < self.model.rowCount():
            idx = self.model.index(pno)
            self.list.setCurrentIndex(idx)
            self.list.scrollTo(idx)

    def _clicked(self, idx) -> None:
        if self.view is not None:
            self.view.goto(idx.row())
            self.view.setFocus()
