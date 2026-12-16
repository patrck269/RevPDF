"""Comment properties: colors, opacity, line style, line endings, font size, author, contents."""
from __future__ import annotations

import pymupdf
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from revpdf.core.ops import annots
from revpdf.core.ops.annots import Style
from revpdf.core.session import CommandError
from revpdf.ui.tools.annot_tools import TEXT_KINDS, set_tool_style, tool_style

LINE_ENDS = [
    ("None", pymupdf.PDF_ANNOT_LE_NONE),
    ("Open arrow", pymupdf.PDF_ANNOT_LE_OPEN_ARROW),
    ("Closed arrow", pymupdf.PDF_ANNOT_LE_CLOSED_ARROW),
    ("Reverse open arrow", pymupdf.PDF_ANNOT_LE_R_OPEN_ARROW),
    ("Reverse closed arrow", pymupdf.PDF_ANNOT_LE_R_CLOSED_ARROW),
    ("Circle", pymupdf.PDF_ANNOT_LE_CIRCLE),
    ("Square", pymupdf.PDF_ANNOT_LE_SQUARE),
    ("Diamond", pymupdf.PDF_ANNOT_LE_DIAMOND),
    ("Butt", pymupdf.PDF_ANNOT_LE_BUTT),
    ("Slash", pymupdf.PDF_ANNOT_LE_SLASH),
]
DASHES = [("Solid", ()), ("Dashed", (4, 3)), ("Dotted", (1, 2))]

FILL_KINDS = {"rect", "ellipse", "polygon", "cloud", "line", "arrow", "polyline", "textbox", "typewriter", "callout"}
LINE_KINDS = {"rect", "ellipse", "polygon", "cloud", "line", "arrow", "polyline", "ink", "textbox", "callout"}
NO_COLOR_KINDS = {"stamp", "attach"}


def _qc(c) -> QColor:
    return QColor.fromRgbF(*(float(v) for v in c[:3])) if c else QColor(0, 0, 0)


class ColorButton(QPushButton):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = tuple(color) if color else (0, 0, 0)
        self.setFixedWidth(60)
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self) -> None:
        self.setStyleSheet(f"background-color: {_qc(self.color).name()};")

    def _pick(self) -> None:
        c = QColorDialog.getColor(_qc(self.color), self, "Choose Color")
        if c.isValid():
            self.color = (round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4))
            self._paint()


class AnnotPropertiesDialog(QDialog):
    """Edit a Style for one comment `kind` (annot_tools tool name); author/contents None = hidden."""

    def __init__(self, parent, style: Style, kind: str, *, author: str | None = None, contents: str | None = None,
                 allow_default: bool = True, title: str = "Comment Properties"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.kind = kind
        self.base = style
        form = QFormLayout()
        is_text = kind in TEXT_KINDS

        self.color = None
        if kind not in NO_COLOR_KINDS:
            self.color = ColorButton(style.text_color if is_text else (style.stroke or (0, 0, 0)), self)
            form.addRow("Text color:" if is_text else "Color:", self.color)

        self.fill = self.no_fill = None
        if kind in FILL_KINDS:
            self.fill = ColorButton(style.fill or (1, 1, 1), self)
            self.no_fill = QCheckBox("No fill", self)
            self.no_fill.setChecked(style.fill is None)
            self.no_fill.toggled.connect(lambda on: self.fill.setEnabled(not on))
            self.fill.setEnabled(style.fill is not None)
            row = QWidget(self)
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(self.fill)
            h.addWidget(self.no_fill)
            h.addStretch(1)
            form.addRow("Fill:", row)

        self.opacity = QSpinBox(self)
        self.opacity.setRange(5, 100)
        self.opacity.setSuffix(" %")
        self.opacity.setValue(round(style.opacity * 100))
        form.addRow("Opacity:", self.opacity)

        self.width = self.dash = None
        if kind in LINE_KINDS:
            self.width = QDoubleSpinBox(self)
            self.width.setRange(0, 24)
            self.width.setSingleStep(0.5)
            self.width.setSuffix(" pt")
            self.width.setValue(style.width)
            form.addRow("Line width:" if not is_text else "Border width:", self.width)
            self.dash = QComboBox(self)
            for name, d in DASHES:
                self.dash.addItem(name, d)
            idx = next((i for i, (_n, d) in enumerate(DASHES) if tuple(d) == tuple(style.dashes)), -1)
            if idx < 0:
                self.dash.addItem("Custom", tuple(style.dashes))
                idx = self.dash.count() - 1
            self.dash.setCurrentIndex(idx)
            form.addRow("Line style:", self.dash)

        self.le_start = self.le_end = None
        if kind in ("line", "arrow", "polyline", "callout"):
            if kind != "callout":
                self.le_start = self._ends(style.line_ends[0])
                form.addRow("Line start:", self.le_start)
            self.le_end = self._ends(style.line_ends[1])
            form.addRow("Line end:", self.le_end)

        self.fontsize = None
        if is_text:
            self.fontsize = QDoubleSpinBox(self)
            self.fontsize.setRange(4, 144)
            self.fontsize.setSuffix(" pt")
            self.fontsize.setValue(style.fontsize)
            form.addRow("Font size:", self.fontsize)

        self.author = None
        if author is not None:
            self.author = QLineEdit(author, self)
            form.addRow("Author:", self.author)
        self.contents = None
        if contents is not None:
            self.contents = QPlainTextEdit(self)
            self.contents.setPlainText(contents)
            self.contents.setMinimumHeight(80)
            form.addRow("Text:" if is_text else "Comment:", self.contents)

        self.make_default = None
        if allow_default:
            self.make_default = QCheckBox("Make these properties the default for this tool", self)
            form.addRow("", self.make_default)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

    def _ends(self, value: int) -> QComboBox:
        cb = QComboBox(self)
        for name, v in LINE_ENDS:
            cb.addItem(name, v)
        cb.setCurrentIndex(max(0, cb.findData(int(value))))
        return cb

    def style(self) -> Style:
        s = Style.from_dict(self.base.to_dict())
        if self.color is not None:
            if self.kind in TEXT_KINDS:
                s.text_color = self.color.color
                if s.stroke is not None:
                    s.stroke = self.color.color
            else:
                s.stroke = self.color.color
        if self.fill is not None:
            s.fill = None if self.no_fill.isChecked() else self.fill.color
        s.opacity = self.opacity.value() / 100
        if self.width is not None:
            s.width = self.width.value()
            s.dashes = tuple(self.dash.currentData() or ())
        if self.le_end is not None:
            start = self.le_start.currentData() if self.le_start is not None else s.line_ends[0]
            s.line_ends = (int(start), int(self.le_end.currentData()))
        if self.fontsize is not None:
            s.fontsize = self.fontsize.value()
        return s

    def values(self) -> tuple[Style, str | None, str | None, bool]:
        return (self.style(), self.author.text() if self.author is not None else None,
                self.contents.toPlainText() if self.contents is not None else None,
                bool(self.make_default and self.make_default.isChecked()))


def edit_annot_properties(win, view, pno: int, xref: int) -> bool:
    """Properties dialog for one comment; applies the result as one command."""
    try:
        info = annots.get_annot(view.doc, pno, xref)
        style = annots.read_style(view.doc, pno, xref)
    except CommandError as e:
        win.warn(str(e))
        return False
    kind = annots.annot_kind(info, style)
    dlg = AnnotPropertiesDialog(win, style, kind, author=info.author, contents=info.contents)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    new, author, contents, make_default = dlg.values()
    if make_default:
        set_tool_style(kind, new)
    return win.run_command("Comment Properties", lambda d: annots.update_annot(
        d, pno, xref, style=new, author=author if author != info.author else None,
        contents=contents if contents != info.contents else None), session=view.session)


def edit_tool_defaults(win, kind: str, label: str) -> bool:
    """Properties dialog for a comment tool's default style."""
    dlg = AnnotPropertiesDialog(win, tool_style(kind), kind, allow_default=False, title=f"{label} Defaults")
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    set_tool_style(kind, dlg.style())
    return True
