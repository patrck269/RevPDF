"""Print dialog (custom, deterministic) and print preview sharing one paint function."""
from __future__ import annotations

from dataclasses import dataclass

import pymupdf
from PySide6.QtCore import QRectF
from PySide6.QtGui import QPageLayout, QPainter
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo, QPrintPreviewDialog
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.ops.pages import parse_ranges
from revpdf.core.render import pixmap_to_qimage
from revpdf.settings import settings


@dataclass
class PrintOptions:
    pnos: list[int]
    scaling: str = "fit"  # fit | actual | shrink
    orientation: str = "auto"  # auto | portrait | landscape
    grayscale: bool = False
    annots: bool = True


def paint_document(printer, doc: pymupdf.Document, opts: PrintOptions) -> None:
    """Paint pages on any QPagedPaintDevice (QPrinter, QPdfWriter)."""
    painter = QPainter()
    started = False
    for pno in opts.pnos:
        page = doc[pno]
        if opts.orientation == "auto":
            land = page.rect.width > page.rect.height
        else:
            land = opts.orientation == "landscape"
        printer.setPageOrientation(QPageLayout.Orientation.Landscape if land else QPageLayout.Orientation.Portrait)
        if not started:
            if not painter.begin(printer):
                raise RuntimeError("Cannot start printing")
            started = True
        else:
            printer.newPage()
        res = printer.resolution()
        dpi = max(36, min(res, settings.print_dpi))
        pix = page.get_pixmap(dpi=dpi, annots=opts.annots, alpha=False,
                              colorspace=pymupdf.csGRAY if opts.grayscale else pymupdf.csRGB)
        img = pixmap_to_qimage(pix)
        area = printer.pageLayout().paintRectPixels(res)
        W, H = area.width(), area.height()
        pw, ph = page.rect.width / 72 * res, page.rect.height / 72 * res
        fit = min(W / pw, H / ph)
        scale = {"fit": fit, "actual": 1.0, "shrink": min(1.0, fit)}.get(opts.scaling, fit)
        w, h = pw * scale, ph * scale
        painter.drawImage(QRectF((W - w) / 2, (H - h) / 2, w, h), img)
    if started:
        painter.end()


class PrintDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        self.setWindowTitle("Print")
        doc = tab.session.doc
        form = QFormLayout()
        self.printer_box = QComboBox()
        default = QPrinterInfo.defaultPrinterName()
        for info in QPrinterInfo.availablePrinters():
            self.printer_box.addItem(info.printerName())
        if default:
            self.printer_box.setCurrentText(default)
        form.addRow("Printer:", self.printer_box)

        pages = QWidget()
        pl = QHBoxLayout(pages)
        pl.setContentsMargins(0, 0, 0, 0)
        self.r_all = QRadioButton("All")
        self.r_cur = QRadioButton("Current page")
        self.r_range = QRadioButton("Pages")
        self.range = QLineEdit(f"1-{doc.page_count}")
        self.range.textEdited.connect(lambda _t: self.r_range.setChecked(True))
        grp = QButtonGroup(self)
        for b in (self.r_all, self.r_cur, self.r_range):
            grp.addButton(b)
            pl.addWidget(b)
        pl.addWidget(self.range)
        self.r_all.setChecked(True)
        form.addRow("Pages:", pages)
        self.copies = QSpinBox()
        self.copies.setRange(1, 999)
        form.addRow("Copies:", self.copies)
        self.scaling = QComboBox()
        self.scaling.addItem("Fit to paper", "fit")
        self.scaling.addItem("Actual size", "actual")
        self.scaling.addItem("Shrink oversized pages", "shrink")
        form.addRow("Page sizing:", self.scaling)
        self.orient = QComboBox()
        self.orient.addItem("Auto portrait/landscape", "auto")
        self.orient.addItem("Portrait", "portrait")
        self.orient.addItem("Landscape", "landscape")
        form.addRow("Orientation:", self.orient)
        self.duplex = QComboBox()
        self.duplex.addItem("One-sided", QPrinter.DuplexMode.DuplexNone)
        self.duplex.addItem("Two-sided, flip on long edge", QPrinter.DuplexMode.DuplexLongSide)
        self.duplex.addItem("Two-sided, flip on short edge", QPrinter.DuplexMode.DuplexShortSide)
        form.addRow("Duplex:", self.duplex)
        self.gray = QCheckBox("Print in grayscale")
        self.annots = QCheckBox("Print comments and form fields")
        self.annots.setChecked(True)
        form.addRow("", self.gray)
        form.addRow("", self.annots)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.print_btn = bb.addButton("Print", QDialogButtonBox.ButtonRole.AcceptRole)
        preview = QPushButton("Preview…")
        bb.addButton(preview, QDialogButtonBox.ButtonRole.ActionRole)
        preview.clicked.connect(self._preview)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.print_btn.setEnabled(self.printer_box.count() > 0)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)

    def options(self) -> PrintOptions | None:
        doc = self.tab.session.doc
        if self.r_cur.isChecked():
            pnos = [self.tab.view.current_page]
        elif self.r_range.isChecked():
            try:
                pnos = parse_ranges(self.range.text(), doc.page_count)
            except ValueError as e:
                self.win.warn(str(e))
                return None
        else:
            pnos = list(range(doc.page_count))
        return PrintOptions(pnos, self.scaling.currentData(), self.orient.currentData(), self.gray.isChecked(),
                            self.annots.isChecked())

    def make_printer(self) -> QPrinter:
        name = self.printer_box.currentText()
        info = QPrinterInfo.printerInfo(name) if name else QPrinterInfo.defaultPrinter()
        printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
        printer.setCopyCount(self.copies.value())
        printer.setDuplex(self.duplex.currentData())
        printer.setDocName(self.tab.session.title)
        return printer

    def _preview(self) -> None:
        opts = self.options()
        if opts is None:
            return
        printer = self.make_printer()
        dlg = QPrintPreviewDialog(printer, self)
        dlg.paintRequested.connect(lambda p: paint_document(p, self.tab.session.doc, opts))
        dlg.exec()

    def accept(self) -> None:
        opts = self.options()
        if opts is None:
            return
        try:
            paint_document(self.make_printer(), self.tab.session.doc, opts)
        except RuntimeError as e:
            self.win.warn(str(e))
            return
        super().accept()


def print_preview(win, tab) -> None:
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    opts = PrintOptions(list(range(tab.session.doc.page_count)))
    dlg = QPrintPreviewDialog(printer, win)
    dlg.paintRequested.connect(lambda p: paint_document(p, tab.session.doc, opts))
    dlg.exec()
