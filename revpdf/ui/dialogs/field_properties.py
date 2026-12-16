"""Field Properties dialog: General, Appearance, Options and script tabs."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from revpdf.core.ops import forms

VALUE_KINDS = ("text", "combo", "list")


def _to_qcolor(c) -> QColor:
    c = tuple(c)
    if len(c) == 1:
        return QColor.fromRgbF(c[0], c[0], c[0])
    if len(c) == 4:  # CMYK
        return QColor.fromCmykF(*c)
    return QColor.fromRgbF(*c[:3])


def _from_qcolor(q: QColor) -> tuple:
    return (round(q.redF(), 4), round(q.greenF(), 4), round(q.blueF(), 4))


class ColorButton(QWidget):
    """Swatch button + optional "None" check box."""

    def __init__(self, color, allow_none: bool, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.button = QPushButton()
        self.button.setFixedWidth(60)
        self.button.clicked.connect(self._pick)
        lay.addWidget(self.button)
        self.none = QCheckBox("None") if allow_none else None
        if self.none is not None:
            lay.addWidget(self.none)
            self.none.toggled.connect(lambda on: self.button.setEnabled(not on))
        lay.addStretch(1)
        self._color = _to_qcolor(color) if color else QColor(0, 0, 0)
        if self.none is not None:
            self.none.setChecked(color is None)
        self._paint()

    def _paint(self) -> None:
        self.button.setStyleSheet(f"background-color: {self._color.name()};")

    def _pick(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Color")
        if c.isValid():
            self.set_color(c)

    def set_color(self, c: QColor) -> None:
        self._color = QColor(c)
        if self.none is not None:
            self.none.setChecked(False)
        self._paint()

    def value(self):
        if self.none is not None and self.none.isChecked():
            return None
        return _from_qcolor(self._color)


def _script_editor(text: str) -> QPlainTextEdit:
    e = QPlainTextEdit(text)
    e.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    e.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    return e


class OptionsEditor(QWidget):
    """Item list editor for dropdowns and list boxes."""

    def __init__(self, options: list[str], parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Item text")
        self.entry.returnPressed.connect(self.add)
        left.addWidget(self.entry)
        self.list = QListWidget()
        self.list.addItems(options)
        left.addWidget(self.list)
        lay.addLayout(left, 1)
        btns = QVBoxLayout()
        for text, fn in (("Add", self.add), ("Remove", self.remove), ("Up", lambda: self.shift(-1)),
                         ("Down", lambda: self.shift(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

    def add(self) -> None:
        t = self.entry.text().strip()
        if t and t not in self.items():
            self.list.addItem(t)
            self.entry.clear()

    def remove(self) -> None:
        row = self.list.currentRow()
        if row >= 0:
            self.list.takeItem(row)

    def shift(self, step: int) -> None:
        row = self.list.currentRow()
        new = row + step
        if row < 0 or not 0 <= new < self.list.count():
            return
        it = self.list.takeItem(row)
        self.list.insertItem(new, it)
        self.list.setCurrentRow(new)

    def items(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]


class FieldPropertiesDialog(QDialog):
    def __init__(self, spec: forms.FieldSpec, parent=None):
        super().__init__(parent)
        self._orig = copy.deepcopy(spec)
        k = spec.kind
        self.setWindowTitle(f"{forms.KIND_LABELS[k]} Properties")
        self.resize(480, 420)
        tabs = QTabWidget(self)
        self.tabs = tabs

        # General
        g = QWidget()
        gf = QFormLayout(g)
        self.name = QLineEdit(spec.name)
        gf.addRow("Name:", self.name)
        self.tooltip = QLineEdit(spec.label)
        gf.addRow("Tooltip:", self.tooltip)
        self.read_only = QCheckBox("Read only")
        self.read_only.setChecked(bool(spec.flags & forms.READ_ONLY))
        gf.addRow("", self.read_only)
        self.required = QCheckBox("Required")
        self.required.setChecked(bool(spec.flags & forms.REQUIRED))
        gf.addRow("", self.required)
        tabs.addTab(g, "General")

        # Appearance
        a = QWidget()
        af = QFormLayout(a)
        self.fontsize = QDoubleSpinBox()
        self.fontsize.setRange(0, 200)
        self.fontsize.setDecimals(1)
        self.fontsize.setSpecialValueText("Auto")
        self.fontsize.setValue(spec.fontsize or 0)
        self.text_color = ColorButton(spec.text_color or (0, 0, 0), allow_none=False)
        if k not in ("checkbox", "radio", "signature"):
            af.addRow("Font size:", self.fontsize)
            af.addRow("Text color:", self.text_color)
        self.fill_color = ColorButton(spec.fill_color, allow_none=True)
        af.addRow("Fill color:", self.fill_color)
        self.border_color = ColorButton(spec.border_color, allow_none=True)
        af.addRow("Border color:", self.border_color)
        self.border_width = QDoubleSpinBox()
        self.border_width.setRange(0, 12)
        self.border_width.setDecimals(1)
        self.border_width.setValue(spec.border_width or 0)
        af.addRow("Border width:", self.border_width)
        tabs.addTab(a, "Appearance")

        # Options
        o = QWidget()
        of = QFormLayout(o)
        self.value = QLineEdit(spec.value)
        self.multiline = QCheckBox("Multi-line")
        self.password = QCheckBox("Password")
        self.comb = QCheckBox("Comb of characters (uses the maximum length)")
        self.maxlen = QSpinBox()
        self.maxlen.setRange(0, 100000)
        self.maxlen.setSpecialValueText("No limit")
        self.maxlen.setValue(spec.maxlen or 0)
        self.checked = QCheckBox("Checked by default")
        self.options = OptionsEditor(spec.options)
        self.editable = QCheckBox("Allow custom text")
        self.multi = QCheckBox("Multiple selection")
        self.caption = QLineEdit(spec.caption)
        self.selected = QComboBox()
        if k == "text":
            of.addRow("Default value:", self.value)
            for box, flag in ((self.multiline, forms.MULTILINE), (self.password, forms.PASSWORD),
                              (self.comb, forms.COMB)):
                box.setChecked(bool(spec.flags & flag))
                of.addRow("", box)
            of.addRow("Maximum length:", self.maxlen)
        elif k == "checkbox":
            self.checked.setChecked(spec.value not in ("", "Off"))
            of.addRow("", self.checked)
        elif k == "radio":
            of.addRow("Export value:", self.value)
            of.addRow("", QLabel("Radio buttons with the same name form one group."))
        elif k in ("combo", "list"):
            of.addRow("Items:", self.options)
            self._fill_selected(spec.value)
            self.options.list.model().rowsInserted.connect(lambda *_: self._fill_selected(self.selected.currentText()))
            self.options.list.model().rowsRemoved.connect(lambda *_: self._fill_selected(self.selected.currentText()))
            of.addRow("Selected:", self.selected)
            if k == "combo":
                self.editable.setChecked(bool(spec.flags & forms.EDITABLE))
                of.addRow("", self.editable)
            else:
                self.multi.setChecked(bool(spec.flags & forms.MULTI_SELECT))
                of.addRow("", self.multi)
        elif k == "button":
            of.addRow("Caption:", self.caption)
        else:
            of.addRow(QLabel("Sign this field with Protect > Digitally Sign."))
        tabs.addTab(o, "Options")

        # Scripts
        s = spec.scripts
        self.action = _script_editor(s.get("action", ""))
        self.format = _script_editor(s.get("format", ""))
        self.keystroke = _script_editor(s.get("keystroke", ""))
        self.validate = _script_editor(s.get("validate", ""))
        self.calc = _script_editor(s.get("calc", ""))
        tabs.addTab(self._script_tab("JavaScript run when the field is clicked (mouse up):", self.action), "Actions")
        if k in VALUE_KINDS:
            fw = QWidget()
            fl = QVBoxLayout(fw)
            fl.addWidget(QLabel("Format script (event.value → displayed text):"))
            fl.addWidget(self.format, 1)
            fl.addWidget(QLabel("Keystroke script (set event.rc = false to reject a change):"))
            fl.addWidget(self.keystroke, 1)
            tabs.addTab(fw, "Format")
            tabs.addTab(self._script_tab("Validate script (set event.rc = false to reject the value):",
                                         self.validate), "Validate")
            tabs.addTab(self._script_tab('Calculate script, e.g. AFSimple_Calculate("SUM", new Array("a", "b"));',
                                         self.calc), "Calculate")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #b00020;")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs, 1)
        lay.addWidget(self.error)
        lay.addWidget(bb)

    @staticmethod
    def _script_tab(caption: str, editor: QPlainTextEdit) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(caption))
        lay.addWidget(editor, 1)
        return w

    def _fill_selected(self, current: str) -> None:
        self.selected.blockSignals(True)
        self.selected.clear()
        self.selected.addItem("")
        self.selected.addItems(self.options.items())
        i = self.selected.findText(current, Qt.MatchFlag.MatchExactly)
        self.selected.setCurrentIndex(max(i, 0))
        self.selected.blockSignals(False)

    def _accept(self) -> None:
        if not self.name.text().strip():
            self.error.setText("The field needs a name.")
            self.tabs.setCurrentIndex(0)
            return
        if self._orig.kind == "text" and self.comb.isChecked() and not self.maxlen.value():
            self.error.setText("A comb field needs a maximum length.")
            return
        self.accept()

    def spec(self) -> forms.FieldSpec:
        o = self._orig
        k = o.kind
        user_flags = forms.READ_ONLY | forms.REQUIRED | forms.MULTILINE | forms.PASSWORD | forms.COMB | \
            forms.EDITABLE | forms.MULTI_SELECT
        flags = o.flags & ~user_flags
        if self.read_only.isChecked():
            flags |= forms.READ_ONLY
        if self.required.isChecked():
            flags |= forms.REQUIRED
        value = o.value
        if k == "text":
            value = self.value.text()
            for box, flag in ((self.multiline, forms.MULTILINE), (self.password, forms.PASSWORD),
                              (self.comb, forms.COMB)):
                if box.isChecked():
                    flags |= flag
        elif k == "checkbox":
            value = "Yes" if self.checked.isChecked() else ""
        elif k == "radio":
            value = self.value.text().strip() or o.value
        elif k in ("combo", "list"):
            value = self.selected.currentText()
            if k == "combo" and self.editable.isChecked():
                flags |= forms.EDITABLE
            if k == "list" and self.multi.isChecked():
                flags |= forms.MULTI_SELECT
        scripts = {}
        editors = {"action": self.action}
        if k in VALUE_KINDS:
            editors.update(format=self.format, keystroke=self.keystroke, validate=self.validate, calc=self.calc)
        for key, ed in editors.items():
            t = ed.toPlainText().strip()
            if t:
                scripts[key] = t
        return forms.FieldSpec(
            kind=k,
            name=self.name.text().strip(),
            rect=o.rect,
            label=self.tooltip.text().strip(),
            value=value,
            options=self.options.items() if k in ("combo", "list") else list(o.options),
            flags=flags,
            maxlen=self.maxlen.value() if k == "text" else o.maxlen,
            fontsize=self.fontsize.value(),
            text_color=self.text_color.value(),
            fill_color=self.fill_color.value(),
            border_color=self.border_color.value(),
            border_width=self.border_width.value(),
            caption=self.caption.text() if k == "button" else o.caption,
            scripts=scripts,
        )
