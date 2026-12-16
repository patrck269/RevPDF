"""Tinted SVG icons (Lucide, ISC) rendered at 20 and 40 px."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

from revpdf.paths import resource_path

_cache: dict[tuple[str, str], QIcon] = {}


def _color() -> str:
    app = QGuiApplication.instance()
    if app is None:
        return "#202020"
    return app.palette().color(QPalette.ColorRole.WindowText).name()


def _render(svg: bytes, size: int) -> QPixmap:
    r = QSvgRenderer(QByteArray(svg))
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, size, size))
    p.end()
    return QPixmap.fromImage(img)


def icon(name: str) -> QIcon:
    color = _color()
    key = (name, color)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    path = Path(resource_path("icons", f"{name}.svg"))
    ic = QIcon()
    if path.exists():
        svg = path.read_bytes().replace(b"currentColor", color.encode())
        for s in (20, 40):
            ic.addPixmap(_render(svg, s))
    _cache[key] = ic
    return ic


def clear_cache() -> None:
    """Call on palette change; actions re-fetch icons through retint()."""
    _cache.clear()
