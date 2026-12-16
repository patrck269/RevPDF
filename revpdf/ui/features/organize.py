"""Organize pages: thumbnail grid (drag to reorder, drop files to insert) and page commands."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pymupdf
from PySide6.QtCore import QMimeData, QModelIndex, QSize, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QListView, QMenu, QSlider, QWidgetAction

from revpdf.core.ops import pages
from revpdf.core.session import ChangeSet
from revpdf.ui.panels.thumbnails import ThumbModel
from revpdf.ui.tools.crop_tool import CropTool

PAGES_MIME = "application/x-revpdf-pages"
ASSEMBLE = pymupdf.PDF_PERM_ASSEMBLE
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif)"


class OrganizeModel(ThumbModel):
    def __init__(self, win, session, width: int, parent=None):
        super().__init__(session, width, parent)
        self.win = win

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.isValid():
            return base | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        return Qt.ItemFlag.ItemIsDropEnabled

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction | Qt.DropAction.CopyAction

    def supportedDragActions(self):
        return Qt.DropAction.MoveAction

    def mimeTypes(self):
        return [PAGES_MIME, "text/uri-list"]

    def mimeData(self, indexes):
        md = QMimeData()
        rows = sorted({i.row() for i in indexes if i.isValid()})
        md.setData(PAGES_MIME, json.dumps(rows).encode())
        return md

    def canDropMimeData(self, data, action, row, column, parent):
        return data.hasFormat(PAGES_MIME) or data.hasUrls()

    def dropMimeData(self, data, action, row, column, parent) -> bool:
        if row < 0:
            row = parent.row() if parent.isValid() else self.rowCount()
        if data.hasFormat(PAGES_MIME):
            rows = json.loads(bytes(data.data(PAGES_MIME)).decode())
            if rows:
                self.win.run_command("Move Pages", lambda d: pages.move(d, rows, row), session=self.session)
            return False  # the model reloads from the session; the view must not remove rows itself
        if data.hasUrls():
            paths = [u.toLocalFile() for u in data.urls() if u.isLocalFile()]
            if paths:
                insert_files(self.win, self.session, paths, row)
            return False
        return False


class OrganizeGrid(QListView):
    def __init__(self, feature, tab):
        super().__init__(tab)
        self.feature, self.tab = feature, tab
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Snap)
        self.setSpacing(10)
        self.setUniformItemSizes(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.model_ = OrganizeModel(feature.win, tab.session, feature.thumb_width, self)
        self.setModel(self.model_)
        self.set_width(feature.thumb_width)
        tab.session.changed.connect(self._on_changed)
        self.doubleClicked.connect(self._open_page)
        delete = QAction("Delete Pages", self)
        delete.setShortcut(QKeySequence(Qt.Key.Key_Delete))
        delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        delete.triggered.connect(feature.delete_pages)
        self.addAction(delete)

    def set_width(self, w: int) -> None:
        self.model_.set_width(w)
        self.setIconSize(QSize(w, int(w * 1.5)))

    def _on_changed(self, cs: ChangeSet) -> None:
        if cs.pages is None or self.model_.rowCount() != self.tab.session.doc.page_count:
            self.model_.reload()
        else:
            self.model_.refresh_pages(cs.pages)

    def selected_pages(self) -> list[int]:
        return sorted(i.row() for i in self.selectionModel().selectedIndexes())

    def select_pages(self, pnos: list[int]) -> None:
        sm = self.selectionModel()
        sm.clearSelection()
        for p in pnos:
            if 0 <= p < self.model_.rowCount():
                sm.select(self.model_.index(p), sm.SelectionFlag.Select)

    def _open_page(self, idx: QModelIndex) -> None:
        self.feature.win.set_mode("Home")
        self.tab.view.goto(idx.row())

    def contextMenuEvent(self, ev):
        menu = QMenu(self)
        for a in self.feature.context_actions:
            if a is None:
                menu.addSeparator()
            else:
                menu.addAction(a)
        menu.exec(ev.globalPos())


def insert_files(win, session, paths: list[str], at: int) -> bool:
    def fn(d):
        pos = at
        for p in paths:
            before = d.page_count
            pages.insert_file(d, p, pos)
            pos += d.page_count - before
        return ChangeSet(pages=None, toc=True)

    return win.run_command("Insert Pages", fn, session=session)


class OrganizeFeature:
    def __init__(self, win):
        self.win = win
        self.thumb_width = 160
        self.context_actions: list[QAction | None] = []
        win.mode_changed.connect(lambda _m: self.sync())
        win.tab_changed.connect(lambda _t: self.sync())
        self._build_actions()

    # ---------------------------------------------------------------- helpers
    def grid(self, tab=None) -> OrganizeGrid | None:
        tab = tab or self.win.current_tab()
        return tab.extras.get("organize_grid") if tab is not None else None

    def _ensure_grid(self, tab) -> OrganizeGrid:
        g = tab.extras.get("organize_grid")
        if g is None:
            g = OrganizeGrid(self, tab)
            tab.extras["organize_grid"] = g
            tab.stack.addWidget(g)
        return g

    def sync(self) -> None:
        tab = self.win.current_tab()
        if tab is None:
            return
        if self.win.current_mode() == "Organize":
            g = self._ensure_grid(tab)
            tab.stack.setCurrentWidget(g)
            if not g.selected_pages():
                g.select_pages([tab.view.current_page])
        else:
            tab.show_view()

    def grid_active(self, tab) -> bool:
        g = self.grid(tab)
        return g is not None and tab.stack.currentWidget() is g

    def selected_pages(self) -> list[int]:
        tab = self.win.current_tab()
        if tab is None:
            return []
        if self.grid_active(tab):
            sel = self.grid(tab).selected_pages()
            if sel:
                return sel
        return [tab.view.current_page]

    def _run(self, label: str, fn) -> bool:
        return self.win.run_command(label, fn)

    def _tab(self):
        return self.win.current_tab()

    # ---------------------------------------------------------------- commands
    def rotate(self, delta: int) -> None:
        sel = self.selected_pages()
        if sel and self._run("Rotate Pages", lambda d: pages.rotate(d, sel, delta)):
            self._reselect(sel)

    def delete_pages(self) -> None:
        sel = self.selected_pages()
        if not sel:
            return
        if not self.confirm(f"Delete {len(sel)} page{'s' if len(sel) > 1 else ''}?"):
            return
        self._run("Delete Pages", lambda d: pages.delete(d, sel))

    def duplicate(self) -> None:
        sel = self.selected_pages()
        if sel:
            self._run("Duplicate Pages", lambda d: pages.duplicate(d, sel))

    def reverse(self) -> None:
        self._run("Reverse Pages", pages.reverse)

    def insert_from_file(self) -> None:
        from revpdf.ui.dialogs.insert_pages import InsertFileDialog

        tab = self._tab()
        sel = self.selected_pages()
        dlg = InsertFileDialog(self.win, tab.session.doc.page_count, sel[-1] if sel else 0)
        if not dlg.exec():
            return
        path = dlg.path.text().strip()
        if not path or not os.path.exists(path):
            self.win.warn("Choose an existing file.")
            return
        self.insert_file_range(path, dlg.pos.index(), dlg.range.text())

    def insert_file_range(self, path: str, at: int, range_text: str = "") -> bool:
        tab = self._tab()
        password = None
        src = pymupdf.open(path)
        try:
            if src.needs_pass:
                from revpdf.ui.dialogs.password import ask_password

                password = ask_password(self.win, Path(path).name)
                if password is None or not src.authenticate(password):
                    self.win.warn("Incorrect password")
                    return False
            count = src.page_count
        finally:
            src.close()
        try:
            sel = pages.parse_ranges(range_text, count) if range_text.strip() else list(range(count))
        except ValueError as e:
            self.win.warn(str(e))
            return False
        runs = pages._runs(sel)

        def fn(d):
            pos = at
            for a, b in runs:
                pages.insert_file(d, path, pos, password, a, b)
                pos += b - a + 1
            return ChangeSet(pages=None, toc=True)

        return self.win.run_command("Insert Pages", fn, session=tab.session)

    def insert_blank(self) -> None:
        from revpdf.ui.dialogs.insert_pages import BlankPageDialog

        tab = self._tab()
        sel = self.selected_pages()
        cur = sel[-1] if sel else 0
        r = tab.session.doc[cur].rect
        dlg = BlankPageDialog(self.win, tab.session.doc.page_count, cur, (r.width, r.height))
        if not dlg.exec():
            return
        w, h = dlg.page_size()
        at, n = dlg.pos.index(), dlg.count.value()
        self._run("Insert Blank Pages", lambda d: pages.insert_blank(d, at, w, h, n))

    def insert_images(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self.win, "Insert Images", "", IMAGE_FILTER)
        if paths:
            sel = self.selected_pages()
            insert_files(self.win, self._tab().session, paths, (sel[-1] + 1) if sel else 0)

    def extract(self) -> None:
        from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QVBoxLayout

        tab = self._tab()
        sel = self.selected_pages()
        dlg = QDialog(self.win)
        dlg.setWindowTitle("Extract Pages")
        rng = QLineEdit(_ranges_text(sel))
        delete_after = QCheckBox("Delete pages after extracting")
        form = QFormLayout()
        form.addRow("Pages:", rng)
        form.addRow("", delete_after)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addLayout(form)
        lay.addWidget(bb)
        if not dlg.exec():
            return
        self.extract_pages(rng.text(), delete_after.isChecked())

    def extract_pages(self, range_text: str, delete_after: bool = False) -> bool:
        tab = self._tab()
        try:
            pnos = pages.parse_ranges(range_text, tab.session.doc.page_count)
        except ValueError as e:
            self.win.warn(str(e))
            return False
        data = pages.extract(tab.session.doc, pnos)
        title = f"{Path(tab.session.title).stem}_pages.pdf"
        session = tab.session
        if delete_after:
            if not self.win.run_command("Delete Pages", lambda d: pages.delete(d, pnos), session=session):
                return False
        self.win.open_bytes(data, title)
        return True

    def replace(self) -> None:
        sel = self.selected_pages()
        path, _ = QFileDialog.getOpenFileName(self.win, "Replace Pages With", "",
                                              "PDF and images (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp)")
        if path and sel:
            self._run("Replace Pages", lambda d: pages.replace(d, sel, path))

    def split(self) -> None:
        from revpdf.ui.dialogs.split import SplitDialog

        SplitDialog(self.win, self._tab()).exec()

    def crop(self) -> None:
        from revpdf.ui.dialogs.crop import CropDialog

        CropDialog(self.win, self._tab()).exec()

    def labels(self) -> None:
        from revpdf.ui.dialogs.page_labels import PageLabelsDialog

        PageLabelsDialog(self.win, self._tab()).exec()

    def combine(self) -> None:
        from revpdf.ui.dialogs.combine import CombineDialog

        tab = self._tab()
        initial = [tab.session.source_path] if tab is not None and tab.session.source_path else []
        CombineDialog(self.win, initial).exec()

    def confirm(self, text: str) -> bool:
        from PySide6.QtWidgets import QMessageBox

        return QMessageBox.question(self.win, "RevPDF", text) == QMessageBox.StandardButton.Yes

    def _reselect(self, sel: list[int]) -> None:
        g = self.grid()
        if g is not None and self.grid_active(self._tab()):
            g.select_pages(sel)

    def set_thumb_width(self, w: int) -> None:
        self.thumb_width = w
        for tab in self.win.tabs_list():
            g = self.grid(tab)
            if g is not None:
                g.set_width(w)

    # ---------------------------------------------------------------- registration
    def _build_actions(self) -> None:
        win, A = self.win, self.win.action
        M = "Organize"
        ins_file = A("Insert From &File…", "file-plus", None, self.insert_from_file, tip="Insert pages from a file")
        ins_blank = A("Insert &Blank Page…", "file", None, self.insert_blank)
        ins_img = A("Insert From &Images…", "file-image", None, self.insert_images)
        for a in (ins_file, ins_blank, ins_img):
            win.add_action(M, "Document/&Insert Pages", a, perm=ASSEMBLE)
        extract = A("E&xtract Pages…", "file-output", None, self.extract)
        replace = A("&Replace Pages…", "replace", None, self.replace)
        split = A("&Split Document…", "split", None, self.split)
        delete = A("&Delete Pages", "trash-2", "Ctrl+Shift+D", self.delete_pages)
        rot_cw = A("Rotate Pages &Clockwise", "rotate-cw", "Ctrl+Shift+R", lambda: self.rotate(90))
        rot_ccw = A("Rotate Pages Counterclock&wise", "rotate-ccw", "Ctrl+Shift+L", lambda: self.rotate(-90))
        dup = A("D&uplicate Pages", "copy-plus", None, self.duplicate)
        rev = A("Re&verse Pages", "arrow-down-up", None, self.reverse)
        crop = A("&Crop Pages…", "crop", None, self.crop)
        labels = A("Page &Labels…", "tag", None, self.labels)
        win.add_action(M, "Document", extract, perm=pymupdf.PDF_PERM_COPY, separator_before=True)
        win.add_action(M, "Document", replace, perm=ASSEMBLE)
        win.add_action(M, "Document", split, perm=pymupdf.PDF_PERM_COPY)
        win.add_action(M, "Document", delete, perm=ASSEMBLE, separator_before=True)
        win.add_action(M, "Document", rot_cw, perm=ASSEMBLE)
        win.add_action(M, "Document", rot_ccw, perm=ASSEMBLE)
        win.add_action(M, "Document", dup, perm=ASSEMBLE)
        win.add_action(M, "Document", rev, perm=ASSEMBLE)
        win.add_action(M, "Document", crop, perm=ASSEMBLE, separator_before=True)
        win.make_tool_action(M, "Document", "Crop &Tool", "square-dashed", CropTool, perm=ASSEMBLE,
                             tip="Drag a crop rectangle on the page, then press Enter")
        win.add_action(M, "Document", labels, perm=ASSEMBLE)
        combine = A("C&ombine Files…", "combine", None, self.combine, tip="Combine files into one PDF")
        win.add_action(M, "File/Create", combine, needs_doc=False, separator_before=True)

        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(100, 400)
        slider.setValue(self.thumb_width)
        slider.setFixedWidth(140)
        slider.setToolTip("Thumbnail size")
        slider.valueChanged.connect(self.set_thumb_width)
        wa = QWidgetAction(win)
        wa.setDefaultWidget(slider)
        wa.setText("Thumbnail size")
        win.add_action(M, None, wa, separator_before=True)
        self.context_actions = [ins_file, ins_blank, extract, replace, None, delete, rot_cw, rot_ccw, dup, None, crop]


def _ranges_text(pnos: list[int]) -> str:
    return ", ".join(f"{a + 1}" if a == b else f"{a + 1}-{b + 1}" for a, b in pages._runs(sorted(pnos)))


def register(win) -> None:
    win.organize = OrganizeFeature(win)
