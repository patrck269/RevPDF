"""One page in the viewer scene; paints cached tiles, queues missing ones."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem

from revpdf.core.render import TILE, TileCache

if TYPE_CHECKING:
    from revpdf.ui.viewer.view import PdfView


class PageItem(QGraphicsItem):
    SHADOW = 3.0

    def __init__(self, view: "PdfView", pno: int, width: float, height: float):
        super().__init__()
        self.view = view
        self.pno = pno
        self.w = width
        self.h = height
        self.last_scale = 0.0  # device scale used in the latest paint (tests inspect it)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)

    def set_size(self, w: float, h: float) -> None:
        if (w, h) != (self.w, self.h):
            self.prepareGeometryChange()
            self.w, self.h = w, h

    def boundingRect(self) -> QRectF:
        return QRectF(-1, -1, self.w + self.SHADOW + 2, self.h + self.SHADOW + 2)

    def page_rect(self) -> QRectF:
        return QRectF(0, 0, self.w, self.h)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None) -> None:
        view = self.view
        page = self.page_rect()
        painter.fillRect(QRectF(self.SHADOW, self.SHADOW, self.w, self.h), QColor(0, 0, 0, 60))
        painter.fillRect(page, Qt.GlobalColor.white)
        scale = view.device_scale()
        self.last_scale = scale
        exposed = option.exposedRect.intersected(page)
        if exposed.isEmpty():
            return
        rev = view.page_revision(self.pno)
        preview = view.preview_image(self.pno, rev)
        tsz = TILE / scale
        tx0, ty0 = int(exposed.left() // tsz), int(exposed.top() // tsz)
        tx1, ty1 = int(math.ceil(exposed.right() / tsz)), int(math.ceil(exposed.bottom() / tsz))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for ty in range(ty0, ty1):
            for tx in range(tx0, tx1):
                target = QRectF(tx * tsz, ty * tsz, tsz, tsz).intersected(page)
                if target.isEmpty():
                    continue
                key = TileCache.key(self.pno, rev, scale, tx, ty)
                img = view.tiles.get(key)
                if img is not None:
                    painter.drawImage(target, img)
                    continue
                view.request_tile(self.pno, rev, scale, tx, ty, target)
                if preview is not None:
                    sx = preview.width() / self.w
                    sy = preview.height() / self.h
                    src = QRectF(target.left() * sx, target.top() * sy, target.width() * sx, target.height() * sy)
                    painter.drawImage(target, preview, src)
        painter.setPen(QPen(QColor(0, 0, 0, 90), 0))
        painter.drawRect(page)
