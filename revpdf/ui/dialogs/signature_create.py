"""Create a Fill & Sign signature: draw it, type it, or import an image."""
from __future__ import annotations

import io

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.ops import fillsign
from revpdf.core.session import CommandError
from revpdf.settings import settings

TYPED_FAMILY = "Segoe Script"
TYPED_POINTS = 48
INK = QColor(16, 32, 96)


def qimage_png(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def crop_to_ink(img: QImage, pad: int = 4) -> bytes | None:
    """PNG of the image cropped to its non-transparent pixels (None when empty)."""
    from PIL import Image

    pil = Image.open(io.BytesIO(qimage_png(img))).convert("RGBA")
    box = pil.getchannel("A").getbbox()
    if box is None:
        return None
    x0, y0, x1, y1 = box
    pil = pil.crop((max(0, x0 - pad), max(0, y0 - pad), min(pil.width, x1 + pad), min(pil.height, y1 + pad)))
    out = io.BytesIO()
    pil.save(out, "PNG")
    return out.getvalue()


def render_typed(name: str, family: str = TYPED_FAMILY, points: float = TYPED_POINTS) -> bytes | None:
    """Name rendered in a script font (points at 96 dpi), transparent PNG cropped to the ink."""
    name = name.strip()
    if not name:
        return None
    font = QFont(family)
    font.setPixelSize(round(points * 96 / 72))
    fm = QFontMetricsF(font)
    w = int(fm.horizontalAdvance(name) + fm.height())
    h = int(fm.height() * 1.6)
    img = QImage(max(w, 1), max(h, 1), QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setFont(font)
    p.setPen(INK)
    p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, name)
    p.end()
    return crop_to_ink(img)


class DrawCanvas(QWidget):
    """Freehand signature pad; strokes are kept as paths and rendered at 2x for export."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 160)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.paths: list[QPainterPath] = []
        self._cur: QPainterPath | None = None

    def clear(self) -> None:
        self.paths.clear()
        self._cur = None
        self.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._cur = QPainterPath(ev.position())
            self._cur.lineTo(ev.position() + QPointF(0.01, 0.01))
            self.paths.append(self._cur)
            self.update()

    def mouseMoveEvent(self, ev):
        if self._cur is not None:
            self._cur.lineTo(ev.position())
            self.update()

    def mouseReleaseEvent(self, ev):
        self._cur = None

    def _pen(self, scale: float = 1.0) -> QPen:
        pen = QPen(INK, 2.5 * scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(255, 255, 255))
        p.setPen(QPen(QColor(200, 200, 200), 1, Qt.PenStyle.DashLine))
        y = self.height() * 0.75
        p.drawLine(QPointF(16, y), QPointF(self.width() - 16, y))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(self._pen())
        for path in self.paths:
            p.drawPath(path)

    def to_png(self) -> bytes | None:
        if not self.paths:
            return None
        scale = 2.0
        img = QImage(int(self.width() * scale), int(self.height() * scale), QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        p.setPen(self._pen())
        for path in self.paths:
            p.drawPath(path)
        p.end()
        return crop_to_ink(img)


class SignatureCreateDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create Signature")
        self.png: bytes | None = None
        self.tabs = QTabWidget(self)

        draw = QWidget()
        dl = QVBoxLayout(draw)
        self.canvas = DrawCanvas()
        dl.addWidget(self.canvas, 1)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.canvas.clear)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(clear)
        dl.addLayout(row)
        self.tabs.addTab(draw, "Draw")

        typed = QWidget()
        tl = QVBoxLayout(typed)
        self.name = QLineEdit(settings.author)
        self.name.textChanged.connect(self._preview_typed)
        tl.addWidget(QLabel("Your name:"))
        tl.addWidget(self.name)
        self.typed_preview = QLabel()
        self.typed_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.typed_preview.setMinimumHeight(110)
        self.typed_preview.setStyleSheet("background: white;")
        tl.addWidget(self.typed_preview, 1)
        self.tabs.addTab(typed, "Type")

        image = QWidget()
        il = QVBoxLayout(image)
        browse = QPushButton("Choose Image…")
        browse.clicked.connect(self._browse)
        il.addWidget(browse, 0, Qt.AlignmentFlag.AlignLeft)
        il.addWidget(QLabel("Near-white pixels become transparent."))
        self.image_preview = QLabel()
        self.image_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_preview.setMinimumHeight(110)
        self.image_preview.setStyleSheet("background: white;")
        il.addWidget(self.image_preview, 1)
        self._image_png: bytes | None = None
        self.tabs.addTab(image, "Image")

        self.error = QLabel("")
        self.error.setStyleSheet("color: #b00020;")
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.error)
        lay.addWidget(bb)
        self._preview_typed()

    def _show(self, label: QLabel, png: bytes | None) -> None:
        if not png:
            label.clear()
            return
        pm = QPixmap()
        pm.loadFromData(png)
        label.setPixmap(pm.scaled(400, 100, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation))

    def _preview_typed(self) -> None:
        self._show(self.typed_preview, render_typed(self.name.text()))

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Signature Image", "",
                                              "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff)")
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                self._image_png = fillsign.image_to_signature(fh.read())
            self.error.setText("")
        except (OSError, CommandError, ValueError) as e:
            self._image_png = None
            self.error.setText(f"Cannot use this image: {e}")
        self._show(self.image_preview, self._image_png)

    def current_png(self) -> bytes | None:
        i = self.tabs.currentIndex()
        if i == 0:
            return self.canvas.to_png()
        if i == 1:
            return render_typed(self.name.text())
        return self._image_png

    def _accept(self) -> None:
        png = self.current_png()
        if not png:
            self.error.setText(["Draw your signature first.", "Type your name first.",
                                "Choose an image first."][self.tabs.currentIndex()])
            return
        self.png = png
        self.accept()


def create_signature(parent=None) -> str | None:
    """Run the dialog; save and return the new signature's path (None if cancelled)."""
    dlg = SignatureCreateDialog(parent)
    if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.png:
        return None
    return str(fillsign.save_signature(dlg.png))
