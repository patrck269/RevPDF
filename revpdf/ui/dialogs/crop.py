"""Crop pages by margins (display orientation) or to the non-white content."""
from __future__ import annotations

import pymupdf
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
)

from revpdf.core.geometry import to_pdf
from revpdf.core.ops import pages
from revpdf.core.session import CommandError

UNITS = {"pt": 1.0, "in": 72.0, "mm": 72.0 / 25.4}


def target_pages(choice: str, page_count: int, current: int, ranges_text: str = "") -> list[int]:
    if choice == "current":
        return [current]
    if choice == "all":
        return list(range(page_count))
    if choice == "odd":
        return list(range(0, page_count, 2))
    if choice == "even":
        return list(range(1, page_count, 2))
    return pages.parse_ranges(ranges_text, page_count)


def margin_rects(doc, pnos: list[int], left: float, top: float, right: float, bottom: float,
                 remove_white: bool = False) -> dict[int, pymupdf.Rect]:
    """Per-page crop rects (unrotated page space) from display-orientation margins in points."""
    out = {}
    for p in pnos:
        page = doc[p]
        if remove_white:
            r = pages.white_margin_rect(page)
            if r is None:
                continue
            out[p] = r
            continue
        w, h = page.rect.width, page.rect.height
        disp = pymupdf.Rect(left, top, w - right, h - bottom)
        if disp.is_empty or disp.width < 1 or disp.height < 1:
            raise CommandError(f"The margins are larger than page {p + 1}")
        out[p] = to_pdf(page, disp)
    return out


class CropDialog(QDialog):
    def __init__(self, win, tab):
        super().__init__(win)
        self.win, self.tab = win, tab
        self.setWindowTitle("Crop Pages")
        self.units = QComboBox()
        self.units.addItems(list(UNITS))
        self.units.setCurrentText("in")
        self._unit = "in"
        self.units.currentTextChanged.connect(self._unit_changed)
        self.m = {}
        grid = QGridLayout()
        for i, key in enumerate(("Top", "Bottom", "Left", "Right")):
            s = QDoubleSpinBox()
            s.setDecimals(3)
            s.setRange(0, 200)
            s.setSingleStep(0.125)
            self.m[key] = s
            grid.addWidget(QLabel(key + ":"), i // 2, (i % 2) * 2)
            grid.addWidget(s, i // 2, (i % 2) * 2 + 1)
        self.white = QCheckBox("Remove white margins")
        self.white.toggled.connect(lambda on: [s.setEnabled(not on) for s in self.m.values()])
        self.choice = {}
        grp = QButtonGroup(self)
        apply_row = QHBoxLayout()
        for key, text in (("current", "Current page"), ("all", "All"), ("odd", "Odd"), ("even", "Even"),
                          ("range", "Pages:")):
            b = QRadioButton(text)
            grp.addButton(b)
            self.choice[key] = b
            apply_row.addWidget(b)
        self.choice["current"].setChecked(True)
        self.range = QLineEdit()
        self.range.textEdited.connect(lambda _t: self.choice["range"].setChecked(True))
        apply_row.addWidget(self.range)
        form = QFormLayout()
        form.addRow("Units:", self.units)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(grid)
        lay.addWidget(self.white)
        lay.addWidget(QLabel("Apply to:"))
        lay.addLayout(apply_row)
        lay.addWidget(bb)

    def _unit_changed(self, unit: str) -> None:
        f = UNITS[self._unit] / UNITS[unit]
        for s in self.m.values():
            s.setMaximum(max(s.maximum(), 14400 / UNITS[unit]))
            s.setValue(s.value() * f)
        self._unit = unit

    def accept(self) -> None:
        doc = self.tab.session.doc
        k = next(key for key, b in self.choice.items() if b.isChecked())
        try:
            pnos = target_pages(k, doc.page_count, self.tab.view.current_page, self.range.text())
        except ValueError as e:
            self.win.warn(str(e))
            return
        u = UNITS[self._unit]
        vals = {key: s.value() * u for key, s in self.m.items()}
        white = self.white.isChecked()

        def fn(d):
            rects = margin_rects(d, pnos, vals["Left"], vals["Top"], vals["Right"], vals["Bottom"], white)
            if not rects:
                raise CommandError("Nothing to crop")
            return pages.crop_each(d, rects)

        if self.win.run_command("Crop Pages", fn, session=self.tab.session):
            super().accept()
