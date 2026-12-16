"""Header & Footer dialog."""
from __future__ import annotations

from PySide6.QtWidgets import QDoubleSpinBox, QGridLayout, QLabel, QLineEdit, QWidget

from revpdf.core.ops import decorate
from revpdf.ui.dialogs.page_decor import ColorButton, DecorDialog

SLOTS = ("left", "center", "right", "footer_left", "footer_center", "footer_right")


class HeaderFooterDialog(DecorDialog):
    title = "Header & Footer"

    def __init__(self, parent, tab):
        super().__init__(parent, tab)
        grid_w = QWidget(self)
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        for c, name in enumerate(("Left", "Center", "Right")):
            grid.addWidget(QLabel(name, grid_w), 0, c + 1)
        grid.addWidget(QLabel("Header", grid_w), 1, 0)
        grid.addWidget(QLabel("Footer", grid_w), 2, 0)
        self.fields: dict[str, QLineEdit] = {}
        for i, slot in enumerate(SLOTS):
            e = QLineEdit(grid_w)
            e.textChanged.connect(self.changed)
            self.fields[slot] = e
            grid.addWidget(e, 1 + i // 3, 1 + i % 3)
        self.form.addRow(grid_w)
        self.form.addRow(QLabel("Tokens: {page}  {pages}  {date}  {file}", self))
        self.size = QDoubleSpinBox(self)
        self.size.setRange(4, 72)
        self.size.setValue(9)
        self.size.setSuffix(" pt")
        self.size.valueChanged.connect(self.changed)
        self.form.addRow("Font size:", self.size)
        self.color = ColorButton((0, 0, 0), self)
        self.color.on_change = self.changed
        self.form.addRow("Color:", self.color)
        self.margin = QDoubleSpinBox(self)
        self.margin.setRange(0, 288)
        self.margin.setValue(36)
        self.margin.setSuffix(" pt")
        self.margin.valueChanged.connect(self.changed)
        self.form.addRow("Margin:", self.margin)
        self.fields["footer_center"].setText("Page {page} of {pages}")
        self.finish_init()

    def validate(self) -> str | None:
        if not any(e.text().strip() for e in self.fields.values()):
            return "Enter header or footer text"
        return None

    def apply(self, doc, pnos, preview_of=None):
        kw = {slot: e.text() for slot, e in self.fields.items()}
        extra = {"page_offset": preview_of, "total_pages": self.count} if preview_of is not None else {}
        return decorate.header_footer(doc, pnos, fontsize=self.size.value(), color=self.color.color(),
                                      margin=self.margin.value(), file_name=self.tab.session.title, **kw, **extra)
