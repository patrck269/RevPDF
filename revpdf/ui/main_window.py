"""Main window: menus, mode tabs + toolbar, document tabs, docks, status bar."""
from __future__ import annotations

import os
from typing import Callable, TypeVar

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QToolBar,
    QWidget,
)

from revpdf.core.session import CommandError, DocumentSession
from revpdf.paths import resource_path
from revpdf.settings import settings
from revpdf.ui import icons
from revpdf.ui.document_tab import DocumentTab
from revpdf.ui.home_page import HomePage
from revpdf.ui.registry import MENUS, MODES
from revpdf.ui.tools.hand import HandTool

T = TypeVar("T")
RESTRICTED_TIP = "Restricted by document security. Use Protect > Security to enter the owner password."
ZOOM_PRESETS = ["Fit Width", "Fit Page", "50%", "75%", "100%", "125%", "150%", "200%", "300%", "400%"]


class _Reg:
    __slots__ = ("action", "needs_doc", "perm", "enabled_when", "tip")

    def __init__(self, action, needs_doc, perm, enabled_when):
        self.action = action
        self.needs_doc = needs_doc
        self.perm = perm
        self.enabled_when = enabled_when
        self.tip = action.toolTip()


class MainWindow(QMainWindow):
    tab_changed = Signal(object)
    mode_changed = Signal(str)
    tool_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("RevPDF")
        ico = resource_path("app.ico")
        if os.path.exists(ico):
            self.setWindowIcon(QIcon(ico))
        self.setAcceptDrops(True)
        self.setDockNestingEnabled(True)
        self.setObjectName("RevPDFMainWindow")

        # hooks for features
        self.form_click_handler: Callable | None = None
        self.annot_click_handler: Callable | None = None
        self.hover_cursors: list[Callable] = []
        self.selection_actions: list[Callable] = []
        self.overlay_painters: list[Callable] = []  # shared by every tab's PdfView

        self._regs: list[_Reg] = []
        self._mode_actions: dict[str, list[QAction]] = {m: [] for m in MODES}
        self._menus: dict[str, QMenu] = {}
        for name in MENUS:
            self._menus[name] = self.menuBar().addMenu("&" + name)
        self._left_docks: list[QDockWidget] = []
        self._right_docks: list[QDockWidget] = []
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self._tool = HandTool(self)
        self._last_tab: DocumentTab | None = None

        # mode tabs + mode toolbar
        self.mode_bar = QTabBar(self)
        self.mode_bar.setDrawBase(False)
        self.mode_bar.setExpanding(False)
        for m in MODES:
            self.mode_bar.addTab(m.replace("&", "&&"))
        mode_tb = QToolBar("Modes", self)
        mode_tb.setObjectName("ModesToolbar")
        mode_tb.setMovable(False)
        mode_tb.addWidget(self.mode_bar)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, mode_tb)
        self.addToolBarBreak()
        self.toolbar = QToolBar("Tools", self)
        self.toolbar.setObjectName("ToolsToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(20, 20))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)
        self.mode_bar.currentChanged.connect(self._on_mode)

        # central widget
        self.home = HomePage(self)
        self.tabs = QTabWidget(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(lambda i: self.close_tab(self.tabs.widget(i)))
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.central = QStackedWidget(self)
        self.central.addWidget(self.home)
        self.central.addWidget(self.tabs)
        self.setCentralWidget(self.central)
        self.home.open_requested.connect(self.open_dialog)
        self.home.path_requested.connect(self.open_path)

        # status bar
        self.page_box = QLineEdit(self)
        self.page_box.setFixedWidth(90)
        self.page_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_box.editingFinished.connect(self._page_box_go)
        self.zoom_box = QComboBox(self)
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(ZOOM_PRESETS)
        self.zoom_box.setFixedWidth(110)
        self.zoom_box.activated.connect(lambda _i: self._zoom_box_go())
        self.zoom_box.lineEdit().editingFinished.connect(self._zoom_box_go)
        self.msg = QLabel(self)
        sb = self.statusBar()
        sb.addWidget(self.msg, 1)
        sb.addPermanentWidget(QLabel("Page", self))
        sb.addPermanentWidget(self.page_box)
        sb.addPermanentWidget(self.zoom_box)
        self._msg_timer = QTimer(self)
        self._msg_timer.setSingleShot(True)
        self._msg_timer.timeout.connect(lambda: self.msg.setText(""))

        from revpdf.ui.features import register_all

        register_all(self)
        self._window_menu_docks()
        self._on_mode(0)
        self._on_tab_changed(-1)
        geo = settings.window_geometry()
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1280, 860)
        state = settings.window_state()
        if state is not None:
            self.restoreState(state)

    # ------------------------------------------------------------------ registry API
    def action(self, text: str, icon_name: str | None = None, shortcut=None, triggered=None,
               checkable: bool = False, tip: str | None = None) -> QAction:
        a = QAction(text, self)
        if icon_name:
            a.setIcon(icons.icon(icon_name))
            a.setProperty("icon_name", icon_name)
        if shortcut is not None:
            if isinstance(shortcut, (list, tuple)):
                a.setShortcuts([QKeySequence(s) for s in shortcut])
            else:
                a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        a.setCheckable(checkable)
        if triggered is not None:
            a.triggered.connect(lambda checked=False, f=triggered: f())
        return a

    def menu(self, path: str) -> QMenu:
        parts = path.split("/")
        m = self._menus[parts[0]]
        key = parts[0]
        for part in parts[1:]:
            key += "/" + part
            sub = self._menus.get(key)
            if sub is None:
                sub = m.addMenu(part)
                self._menus[key] = sub
            m = sub
        return m

    def add_action(self, mode: str | None, menu: str | None, action: QAction, *, needs_doc: bool = True,
                   perm: int | None = None, separator_before: bool = False,
                   enabled_when: Callable | None = None) -> QAction:
        if menu:
            m = self.menu(menu)
            if separator_before and m.actions():
                m.addSeparator()
            m.addAction(action)
        else:
            self.addAction(action)  # keep shortcuts active
        if mode:
            lst = self._mode_actions[mode]
            if separator_before and lst:
                lst.append(None)  # type: ignore[arg-type]
            lst.append(action)
            if mode == self.current_mode():
                self._fill_toolbar()
        self._regs.append(_Reg(action, needs_doc, perm, enabled_when))
        self._apply_reg(self._regs[-1], self.current_tab())
        return action

    def make_tool_action(self, mode: str | None, menu: str | None, text: str, icon_name: str | None,
                         factory: Callable, shortcut=None, perm: int | None = None,
                         tip: str | None = None) -> QAction:
        a = self.action(text, icon_name, shortcut, checkable=True, tip=tip)
        probe = factory(self)
        a.setData(probe.name)
        self.tool_group.addAction(a)
        a.triggered.connect(lambda checked=False, f=factory: self.set_tool(f(self)))
        self.add_action(mode, menu, a, perm=perm)
        if probe.name == self._tool.name:
            a.setChecked(True)
        return a

    def add_dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea, icon: str) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(title.replace(" ", "") + "Dock")
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.toggleViewAction().setIcon(icons.icon(icon))
        dock.toggleViewAction().setProperty("icon_name", icon)
        self.addDockWidget(area, dock)
        group = self._left_docks if area == Qt.DockWidgetArea.LeftDockWidgetArea else self._right_docks
        if group:
            self.tabifyDockWidget(group[0], dock)
        group.append(dock)
        if len(group) > 1:
            group[0].raise_()
        return dock

    def current_tab(self) -> DocumentTab | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, DocumentTab) else None

    def tabs_list(self) -> list[DocumentTab]:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def current_mode(self) -> str:
        i = self.mode_bar.currentIndex() if hasattr(self, "mode_bar") else 0
        return MODES[i] if 0 <= i < len(MODES) else "Home"

    def set_mode(self, mode: str) -> None:
        self.mode_bar.setCurrentIndex(MODES.index(mode))

    def current_tool(self):
        return self._tool

    def set_tool(self, tool) -> None:
        if tool is None:
            tool = HandTool(self)
        tab = self.current_tab()
        if tab is not None:
            tab.view.set_tool(tool)
        self._tool = tool
        for a in self.tool_group.actions():
            a.setChecked(a.data() == tool.name)
        self.tool_changed.emit(tool)

    def warn(self, text: str) -> None:
        QMessageBox.warning(self, "RevPDF", text)

    def info(self, text: str) -> None:
        QMessageBox.information(self, "RevPDF", text)

    def status(self, text: str, ms: int = 5000) -> None:
        self.msg.setText(text)
        if ms > 0:
            self._msg_timer.start(ms)

    def run_command(self, label: str, fn, session=None) -> bool:
        if session is None:
            tab = self.current_tab()
            if tab is None:
                return False
            session = tab.session
        try:
            session.execute(label, fn)
            return True
        except CommandError as e:
            self.warn(str(e))
            return False

    def run_long(self, title: str, fn: Callable[[Callable[[int, int], bool]], T]) -> T | None:
        dlg = QProgressDialog(title, "Cancel", 0, 0, self)
        dlg.setWindowTitle("RevPDF")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(400)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)

        def progress(done: int, total: int) -> bool:
            dlg.setMaximum(max(total, 1))
            dlg.setValue(min(done, max(total, 1)))
            QApplication.processEvents()
            return not dlg.wasCanceled()

        try:
            return fn(progress)
        except CommandError as e:
            if str(e) != "Cancelled":
                self.warn(str(e))
            return None
        finally:
            dlg.close()
            dlg.deleteLater()

    def refresh_actions(self) -> None:
        tab = self.current_tab()
        for r in self._regs:
            self._apply_reg(r, tab)

    def _apply_reg(self, r: _Reg, tab) -> None:
        ok = tab is not None or not r.needs_doc
        restricted = False
        if ok and tab is not None and r.perm is not None and not tab.session.can(r.perm):
            ok, restricted = False, True
        if ok and r.enabled_when is not None:
            try:
                ok = bool(r.enabled_when(tab))
            except Exception:
                ok = False
        r.action.setEnabled(ok)
        r.action.setToolTip(RESTRICTED_TIP if restricted else (r.tip or r.action.text().replace("&", "")))

    # ------------------------------------------------------------------ modes/toolbar
    def _on_mode(self, index: int) -> None:
        self._fill_toolbar()
        self.mode_changed.emit(self.current_mode())

    def _fill_toolbar(self) -> None:
        self.toolbar.clear()
        for a in self._mode_actions.get(self.current_mode(), []):
            if a is None:
                self.toolbar.addSeparator()
            else:
                self.toolbar.addAction(a)

    def _window_menu_docks(self) -> None:
        m = self.menu("Window")
        for d in self._left_docks + self._right_docks:
            m.addAction(d.toggleViewAction())

    def toggle_navigation(self) -> None:
        vis = any(d.isVisible() for d in self._left_docks)
        for d in self._left_docks:
            d.setVisible(not vis and not d.property("hidden_empty"))

    # ------------------------------------------------------------------ documents
    def password_prompt(self, title: str) -> Callable[[], str | None]:
        def cb():
            from revpdf.ui.dialogs.password import ask_password

            return ask_password(self, title)

        return cb

    def open_dialog(self) -> None:
        start = os.path.dirname(settings.recent_files[0]) if settings.recent_files else ""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Open", start,
            "PDF and images (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.xps *.epub);;All files (*)")
        for p in paths:
            self.open_path(p)

    def open_path(self, path: str) -> DocumentTab | None:
        path = os.path.abspath(path)
        for tab in self.tabs_list():
            sp = tab.session.source_path
            if sp and os.path.normcase(sp) == os.path.normcase(path):
                self.tabs.setCurrentWidget(tab)
                return tab
        try:
            session = DocumentSession.open(path, self.password_prompt(os.path.basename(path)))
        except CommandError as e:
            self.warn(f"Cannot open {os.path.basename(path)}: {e}")
            return None
        except Exception as e:  # unreadable/corrupt input
            self.warn(f"Cannot open {os.path.basename(path)}: {e}")
            return None
        if session.source_path:
            settings.add_recent(path)
            self.home.reload()
            self._rebuild_recent_menu()
        return self.add_session(session)

    def open_bytes(self, data: bytes, title: str) -> DocumentTab | None:
        try:
            session = DocumentSession.from_bytes(data, title)
        except Exception as e:
            self.warn(f"Cannot open {title}: {e}")
            return None
        return self.add_session(session)

    def add_session(self, session: DocumentSession) -> DocumentTab:
        tab = DocumentTab(session, self)
        session.dirty_changed.connect(lambda _d, t=tab: self._update_tab_title(t))
        session.history_changed.connect(self.refresh_actions)
        session.history_changed.connect(lambda t=tab: self._update_tab_title(t))
        session.changed.connect(lambda _cs: self.refresh_actions())
        tab.view.page_changed.connect(lambda _p, t=tab: self._update_page_box(t))
        tab.view.zoom_changed.connect(lambda _z, t=tab: self._update_zoom_box(t))
        tab.view.layout_changed.connect(lambda t=tab: self._update_page_box(t))
        idx = self.tabs.addTab(tab, session.title)
        self.tabs.setTabToolTip(idx, session.source_path or session.title)
        self.tabs.setCurrentIndex(idx)
        self.central.setCurrentWidget(self.tabs)
        self._update_tab_title(tab)
        tab.view.set_layout_mode(settings.default_layout if settings.default_layout in
                                 ("single", "continuous", "two_up", "two_up_continuous") else "continuous")
        # fit modes persist in the view and are re-applied when the viewport gets its final size
        self._apply_default_zoom(tab)
        return tab

    def _apply_default_zoom(self, tab: DocumentTab) -> None:
        if tab not in self.tabs_list():
            return
        z = settings.default_zoom
        if z == "fit_page":
            tab.view.fit_page()
        elif z == "actual":
            tab.view.actual()
        elif z.endswith("%"):
            try:
                tab.view.set_zoom(float(z[:-1]) / 100)
            except ValueError:
                tab.view.fit_width()
        else:
            tab.view.fit_width()

    def ask_save(self, tab: DocumentTab) -> QMessageBox.StandardButton:
        return QMessageBox.question(
            self, "RevPDF", f"Save changes to {tab.session.title} before closing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)

    def save_tab(self, tab: DocumentTab, save_as: bool = False) -> bool:
        s = tab.session
        path = s.source_path
        if save_as or not path:
            start = path or os.path.join(os.path.dirname(settings.recent_files[0]) if settings.recent_files else "",
                                         s.title)
            path, _ = QFileDialog.getSaveFileName(self, "Save As", start, "PDF files (*.pdf)")
            if not path:
                return False
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
        try:
            s.save(path)
        except CommandError as e:
            self.warn(str(e))
            return False
        except Exception as e:
            self.warn(f"Save failed: {e}")
            return False
        settings.add_recent(path)
        self.home.reload()
        self._rebuild_recent_menu()
        self._update_tab_title(tab)
        self.status(f"Saved {os.path.basename(path)}")
        return True

    def close_tab(self, tab: DocumentTab | None) -> bool:
        if tab is None:
            return True
        if tab.session.is_dirty:
            self.tabs.setCurrentWidget(tab)
            ans = self.ask_save(tab)
            if ans == QMessageBox.StandardButton.Cancel:
                return False
            if ans == QMessageBox.StandardButton.Save and not self.save_tab(tab):
                return False
        idx = self.tabs.indexOf(tab)
        if self._last_tab is tab:
            self._last_tab = None
        tab.close_session()
        self.tabs.removeTab(idx)
        tab.deleteLater()
        return True

    def close_all(self) -> bool:
        for tab in list(self.tabs_list()):
            if not self.close_tab(tab):
                return False
        return True

    def _on_tab_changed(self, _index: int) -> None:
        tab = self.current_tab()
        if self._last_tab is not None and self._last_tab is not tab:
            try:
                self._last_tab.view.set_tool(None)
            except RuntimeError:
                pass
        self._last_tab = tab
        self.central.setCurrentWidget(self.tabs if tab is not None else self.home)
        if tab is not None:
            tab.view.set_tool(self._tool)
            self._update_page_box(tab)
            self._update_zoom_box(tab)
        else:
            self.page_box.setText("")
        self._update_window_title()
        self.refresh_actions()
        self.tab_changed.emit(tab)

    def _update_tab_title(self, tab: DocumentTab) -> None:
        idx = self.tabs.indexOf(tab)
        if idx < 0:
            return
        s = tab.session
        self.tabs.setTabText(idx, s.title + ("*" if s.is_dirty else ""))
        self.tabs.setTabToolTip(idx, s.source_path or s.title)
        if tab is self.current_tab():
            self._update_window_title()

    def _update_window_title(self) -> None:
        tab = self.current_tab()
        if tab is None:
            self.setWindowTitle("RevPDF")
        else:
            s = tab.session
            self.setWindowTitle(f"{s.title}{'*' if s.is_dirty else ''} - RevPDF")

    def _update_page_box(self, tab: DocumentTab) -> None:
        if tab is self.current_tab():
            self.page_box.setText(f"{tab.view.current_page + 1} / {tab.view.page_count()}")

    def _update_zoom_box(self, tab: DocumentTab) -> None:
        if tab is self.current_tab():
            self.zoom_box.setEditText(f"{tab.view.zoom * 100:.0f}%")

    def _page_box_go(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        txt = self.page_box.text().split("/")[0].strip()
        if txt.isdigit():
            tab.view.goto(int(txt) - 1)
        self._update_page_box(tab)

    def _zoom_box_go(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        t = self.zoom_box.currentText().strip()
        if t == "Fit Width":
            tab.view.fit_width()
        elif t == "Fit Page":
            tab.view.fit_page()
        else:
            try:
                tab.view.set_zoom(float(t.rstrip("%")) / 100)
            except ValueError:
                pass
        self._update_zoom_box(tab)

    def _rebuild_recent_menu(self) -> None:
        cb = getattr(self, "rebuild_recent_menu", None)
        if cb is not None:
            cb()

    # ------------------------------------------------------------------ Qt events
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for url in ev.mimeData().urls():
            if url.isLocalFile():
                self.open_path(url.toLocalFile())
        ev.acceptProposedAction()

    def closeEvent(self, ev):
        if not self.close_all():
            ev.ignore()
            return
        settings.set_window_geometry(self.saveGeometry())
        settings.set_window_state(self.saveState())
        ev.accept()

    def changeEvent(self, ev):
        if ev.type() == QEvent.Type.PaletteChange:
            icons.clear_cache()
            for a in self.findChildren(QAction):
                name = a.property("icon_name")
                if name:
                    a.setIcon(icons.icon(name))
        super().changeEvent(ev)
