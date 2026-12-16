"""Fill & Sign mode: place text, marks and saved signatures as page content."""
from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget, QWidgetAction

from revpdf.core.ops import fillsign
from revpdf.ui import icons
from revpdf.ui.tools.sign_tool import FillTextTool, MarkTool, SignTool

MARKS = [
    ("check", "&Check Mark", "check"),
    ("cross", "C&ross Mark", "x"),
    ("dot", "&Dot", "dot"),
    ("line", "&Line", "minus"),
]
PERM = pymupdf.PDF_PERM_MODIFY


def _thumb(path: Path) -> QIcon:
    pm = QPixmap(str(path))
    if pm.isNull():
        return icons.icon("signature")
    return QIcon(pm.scaled(160, 40, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))


def register(win) -> None:
    win.make_tool_action("Fill & Sign", "Tools/Fill && Sign", "Add &Text", "type", FillTextTool,
                         perm=PERM, tip="Click to type text on the page")
    for kind, text, icon in MARKS:
        win.make_tool_action("Fill & Sign", "Tools/Fill && Sign", text, icon, lambda w, k=kind: MarkTool(w, k),
                             perm=PERM, tip=f"Click to place a {text.replace('&', '').lower()}")

    state = {"last": None}

    def use(path: str | None) -> None:
        if path is None or not Path(path).exists():
            current = win.current_tool().name
            for a in win.tool_group.actions():
                a.setChecked(a.data() == current)
            return
        state["last"] = path
        win.set_tool(SignTool(win, path))

    def create() -> None:
        from revpdf.ui.dialogs.signature_create import create_signature

        use(create_signature(win))

    def start() -> None:
        sigs = fillsign.list_signatures()
        last = state["last"]
        if last and Path(last).exists():
            use(last)
        elif sigs:
            use(str(sigs[-1]))
        else:
            create()

    def delete(path: Path) -> None:
        fillsign.delete_signature(path)
        if state["last"] == str(path):
            state["last"] = None
        tool = win.current_tool()
        if isinstance(tool, SignTool) and tool.png_path == str(path):
            win.set_tool(None)
        menu.close()

    menu = QMenu(win)

    def rebuild() -> None:
        menu.clear()
        for path in reversed(fillsign.list_signatures()):
            row = QWidget(menu)
            lay = QHBoxLayout(row)
            lay.setContentsMargins(6, 2, 6, 2)
            pick = QToolButton(row)
            pick.setIcon(_thumb(path))
            pick.setIconSize(QSize(160, 40))
            pick.setAutoRaise(True)
            pick.setToolTip("Sign with this signature")
            trash = QToolButton(row)
            trash.setIcon(icons.icon("trash-2"))
            trash.setAutoRaise(True)
            trash.setToolTip("Delete this signature")
            lay.addWidget(pick, 1)
            lay.addWidget(trash)
            wa = QWidgetAction(menu)
            wa.setDefaultWidget(row)
            pick.clicked.connect(lambda _c=False, p=str(path): (menu.close(), use(p)))
            trash.clicked.connect(lambda _c=False, p=path: delete(p))
            menu.addAction(wa)
        if not menu.isEmpty():
            menu.addSeparator()
        menu.addAction(icons.icon("pen-line"), "Add Signature…", create)

    menu.aboutToShow.connect(rebuild)

    sign = win.action("&Sign", "signature", None, start, checkable=True,
                      tip="Place your signature; the arrow lists saved signatures")
    sign.setData(SignTool.name)
    sign.setMenu(menu)
    win.tool_group.addAction(sign)
    win.add_action("Fill & Sign", "Tools/Fill && Sign", sign, perm=PERM, separator_before=True)
    win.add_action(None, "Tools/Fill && Sign", win.action("Add Signature…", "pen-line", None, create), perm=PERM)
