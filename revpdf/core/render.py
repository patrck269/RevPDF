"""Page rendering to QImage tiles and an LRU tile cache.

All MuPDF calls stay on the GUI thread (PyMuPDF is not thread-safe).
"""
from __future__ import annotations

from collections import OrderedDict

import pymupdf
from PySide6.QtGui import QImage

TILE = 1024  # device pixels


def pixmap_to_qimage(pix: pymupdf.Pixmap) -> QImage:
    fmt = QImage.Format.Format_RGBA8888 if pix.alpha else (
        QImage.Format.Format_RGB888 if pix.n >= 3 else QImage.Format.Format_Grayscale8
    )
    return QImage(pix.samples_mv, pix.width, pix.height, pix.stride, fmt).copy()


def render_tile(doc: pymupdf.Document, pno: int, scale: float, clip_display: pymupdf.Rect | None,
                annots: bool = True) -> QImage:
    # get_pixmap's clip is in display (rotated) space, unlike other page geometry.
    page = doc[pno]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip_display, alpha=False, annots=annots)
    return pixmap_to_qimage(pix)


class TileCache:
    def __init__(self, budget_bytes: int = 256 * 1024 * 1024):
        self.budget = budget_bytes
        self.used = 0
        self._d: OrderedDict[tuple, QImage] = OrderedDict()

    def get(self, key: tuple) -> QImage | None:
        img = self._d.get(key)
        if img is not None:
            self._d.move_to_end(key)
        return img

    def put(self, key: tuple, img: QImage) -> None:
        old = self._d.pop(key, None)
        if old is not None:
            self.used -= old.sizeInBytes()
        self._d[key] = img
        self.used += img.sizeInBytes()
        while self.used > self.budget and len(self._d) > 1:
            _, ev = self._d.popitem(last=False)
            self.used -= ev.sizeInBytes()

    def clear(self) -> None:
        self._d.clear()
        self.used = 0

    @staticmethod
    def key(pno: int, page_rev: int, scale: float, tx: int, ty: int) -> tuple:
        return (pno, page_rev, round(scale * 1000), tx, ty)
