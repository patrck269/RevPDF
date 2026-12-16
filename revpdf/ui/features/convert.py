"""Convert mode: OCR, reduce size, compare, export, create PDFs, PDF/A."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from revpdf import paths
from revpdf.core.ops import compare, create, export, ocr, optimize, pdfa
from revpdf.core.session import CommandError
from revpdf.ui.dialogs.export_images import default_folder

M = "Convert"
COPY = pymupdf.PDF_PERM_COPY
MODIFY = pymupdf.PDF_PERM_MODIFY
OFFICE_TIP = "Requires Microsoft Office"


class _Busy:
    """Wait cursor around a blocking call without progress reporting (Office COM)."""

    def __enter__(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        return self

    def __exit__(self, *exc):
        QApplication.restoreOverrideCursor()
        return False


class ConvertFeature:
    def __init__(self, win):
        self.win = win
        self.office = create.office_available()
        self.reports: list = []  # open PDF/A report dialogs (non-modal)
        self._build_actions()

    # ---------------------------------------------------------------- helpers
    def _save_path(self, title: str, suggested: str, filt: str) -> str | None:
        p, _ = QFileDialog.getSaveFileName(self.win, title, suggested, filt)
        return p or None

    def _suggest(self, tab, suffix: str, ext: str) -> str:
        return os.path.join(default_folder(tab.session), f"{Path(tab.session.title).stem}{suffix}.{ext}")

    def _open_elsewhere(self, path: str) -> bool:
        """True (and a warning) when path is the source file of an open tab."""
        target = os.path.normcase(os.path.abspath(path))
        for t in self.win.tabs_list():
            sp = t.session.source_path
            if sp and os.path.normcase(sp) == target:
                self.win.warn(f"{os.path.basename(path)} is open in RevPDF. Choose a different file name.")
                return True
        return False

    # ---------------------------------------------------------------- OCR
    def ocr(self, tab, pnos: list[int], language: str, skip_text_pages: bool) -> bool:
        tessdata = str(paths.tessdata_dir())

        def run(progress):
            tab.session.execute("Recognize Text", lambda d: ocr.ocr_pages(
                d, pnos, language, tessdata, skip_text_pages, progress))
            return True

        return bool(self.win.run_long("Recognizing text…", run))

    def ocr_dialog(self) -> None:
        from revpdf.ui.dialogs.ocr import OcrDialog

        tab = self.win.current_tab()
        if tab is None:
            return
        dlg = OcrDialog(self.win, tab)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            pnos, lang, skip = dlg.values()
            if self.ocr(tab, pnos, lang, skip):
                self.win.status(f"Text recognized on {len(pnos)} page(s)")

    # ---------------------------------------------------------------- reduce
    def reduce_to(self, tab, preset: str, path: str, subset_fonts: bool = True) -> str | None:
        """Write a reduced copy to path and open it; returns the size message. The session is untouched."""
        if self._open_elsewhere(path):
            return None
        s = tab.session
        before = Path(s.work).stat().st_size
        dpi, quality = optimize.PRESETS[preset]
        try:
            with _Busy():
                data = optimize.reduce(Path(s.work).read_bytes(), dpi_target=dpi, quality=quality,
                                       subset_fonts=subset_fonts, password=s.password)
            Path(path).write_bytes(data)
        except CommandError as e:
            self.win.warn(str(e))
            return None
        except OSError as e:
            self.win.warn(f"Cannot write {path}: {e.strerror or e}")
            return None
        msg = optimize.size_message(before, len(data))
        self.win.open_path(path)
        self.win.info(f"Reduced {os.path.basename(path)}: {msg}")
        return msg

    def reduce_dialog(self) -> None:
        from revpdf.ui.dialogs.optimize import OptimizeDialog

        tab = self.win.current_tab()
        if tab is None:
            return
        dlg = OptimizeDialog(self.win)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        path = self._save_path("Save Reduced Copy As", self._suggest(tab, "_reduced", "pdf"), "PDF files (*.pdf)")
        if path:
            self.reduce_to(tab, dlg.preset(), path, dlg.subset.isChecked())

    # ---------------------------------------------------------------- compare
    def compare_sources(self, old, new):
        """old/new: DocumentTab or file path. Opens the report in a new tab."""
        from revpdf.ui.dialogs.compare import source_bytes

        try:
            a, ta = source_bytes(self.win, old)
            b, tb = source_bytes(self.win, new)
        except CommandError as e:
            self.win.warn(str(e))
            return None
        except Exception as e:  # unreadable file
            self.win.warn(f"Cannot read the document: {e}")
            return None
        data = self.win.run_long("Comparing documents…",
                                 lambda p: compare.compare(a, b, p, old_title=ta, new_title=tb))
        if data is None:
            return None
        return self.win.open_bytes(data, f"Comparison of {Path(ta).stem} and {Path(tb).stem}.pdf")

    def compare_dialog(self) -> None:
        from revpdf.ui.dialogs.compare import CompareDialog

        dlg = CompareDialog(self.win)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.compare_sources(*dlg.sources())

    # ---------------------------------------------------------------- export
    def export_images(self, tab, pnos: list[int], folder: str, stem: str, fmt: str, dpi: int) -> list[str] | None:
        try:
            files = self.win.run_long("Exporting images…", lambda p: export.to_images(
                tab.session.doc, pnos, folder, stem, fmt, dpi, p))
        except OSError as e:
            self.win.warn(f"Cannot write to {folder}: {e.strerror or e}")
            return None
        if files:
            self.win.status(f"Exported {len(files)} image(s) to {folder}")
        return files

    def export_images_dialog(self) -> None:
        from revpdf.ui.dialogs.export_images import ExportImagesDialog

        tab = self.win.current_tab()
        if tab is None:
            return
        dlg = ExportImagesDialog(self.win, tab)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.export_images(tab, *dlg.values())

    def export_text(self, tab, path: str) -> bool:
        return self._write(path, lambda: export.to_text(tab.session.doc, list(range(tab.session.doc.page_count)), path))

    def export_html(self, tab, path: str) -> bool:
        return self._write(path, lambda: export.to_html(tab.session.doc, list(range(tab.session.doc.page_count)), path))

    def export_docx(self, tab, path: str) -> bool:
        data = tab.session.export_bytes()

        def run(progress):
            export.to_docx(data, path, None, progress)
            return True

        try:
            ok = bool(self.win.run_long("Exporting to Word…", run))
        except OSError as e:
            self.win.warn(f"Cannot write {path}: {e.strerror or e}")
            return False
        if ok:
            self.win.status(f"Exported {os.path.basename(path)}")
        return ok

    def _write(self, path: str, fn) -> bool:
        try:
            with _Busy():
                fn()
        except OSError as e:
            self.win.warn(f"Cannot write {path}: {e.strerror or e}")
            return False
        self.win.status(f"Exported {os.path.basename(path)}")
        return True

    def _export_as(self, title: str, ext: str, filt: str, fn) -> None:
        tab = self.win.current_tab()
        if tab is None:
            return
        path = self._save_path(title, self._suggest(tab, "", ext), filt)
        if path:
            fn(tab, path)

    # ---------------------------------------------------------------- create
    def create_from_images(self, image_paths: list[str], page_size, margin: float = 0):
        try:
            with _Busy():
                data = create.from_images(image_paths, page_size, margin)
        except CommandError as e:
            self.win.warn(str(e))
            return None
        title = Path(image_paths[0]).stem + ".pdf" if len(image_paths) == 1 else "Images.pdf"
        return self.win.open_bytes(data, title)

    def create_from_images_dialog(self) -> None:
        from revpdf.ui.dialogs.create_from_images import CreateFromImagesDialog

        dlg = CreateFromImagesDialog(self.win)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.paths():
            self.create_from_images(dlg.paths(), dlg.page_size(), dlg.margin_pt())

    def create_from_clipboard(self):
        img = QGuiApplication.clipboard().image()
        if img.isNull():
            self.win.warn("The clipboard does not contain an image.")
            return None
        try:
            data = create.from_clipboard_image(img)
        except CommandError as e:
            self.win.warn(str(e))
            return None
        return self.win.open_bytes(data, "Clipboard.pdf")

    def create_blank(self, width: float, height: float, count: int):
        return self.win.open_bytes(create.blank(width, height, count), "Untitled.pdf")

    def create_blank_dialog(self) -> None:
        from revpdf.ui.dialogs.blank_document import BlankDocumentDialog

        dlg = BlankDocumentDialog(self.win)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.create_blank(*dlg.page_size(), dlg.page_count())

    def create_from_office(self, path: str):
        with tempfile.TemporaryDirectory(prefix="revpdf-office-") as tmp:
            out = os.path.join(tmp, Path(path).stem + ".pdf")
            try:
                self.win.status(f"Converting {os.path.basename(path)} with Microsoft Office…", 0)
                with _Busy():
                    create.office_to_pdf(path, out)
                data = Path(out).read_bytes()
            except CommandError as e:
                self.win.warn(str(e))
                return None
            finally:
                self.win.status("")
        return self.win.open_bytes(data, Path(path).stem + ".pdf")

    def create_from_office_dialog(self) -> None:
        exts = []
        for app, group in (("Word", create.WORD_EXT), ("Excel", create.EXCEL_EXT),
                           ("PowerPoint", create.POWERPOINT_EXT)):
            if self.office.get(app):
                exts += sorted(group)
        filt = f"Office files ({' '.join('*' + e for e in exts)});;All files (*)"
        files, _ = QFileDialog.getOpenFileNames(self.win, "Create PDF From Office File", "", filt)
        for p in files:
            self.create_from_office(p)

    # ---------------------------------------------------------------- PDF/A
    def show_report(self, title: str, findings: list[pdfa.Finding], note: str = ""):
        from revpdf.ui.dialogs.pdfa import PdfaReportDialog

        dlg = PdfaReportDialog(self.win, title, findings, note)
        self.reports = [r for r in self.reports if r.isVisible()] + [dlg]
        dlg.show()
        return dlg

    def save_pdfa(self, tab, path: str) -> list[pdfa.Finding] | None:
        """Convert the current document to PDF/A-2b at path, open it and report the built-in check."""
        if self._open_elsewhere(path):
            return None
        s = tab.session
        title = s.doc.metadata.get("title") or Path(s.title).stem
        work, password = s.work, s.password

        def run(progress):
            pdfa.convert(work, path, title=title, password=password, progress=progress)
            return True

        if not self.win.run_long("Converting to PDF/A…", run):
            return None
        new_tab = self.win.open_path(path)
        if new_tab is None:
            return None
        findings = pdfa.check(new_tab.session.doc)
        self.show_report(new_tab.session.title, findings, f"Saved {path}")
        return findings

    def save_pdfa_dialog(self) -> None:
        tab = self.win.current_tab()
        if tab is None:
            return
        path = self._save_path("Save as PDF/A", self._suggest(tab, "_PDFA", "pdf"), "PDF files (*.pdf)")
        if path:
            self.save_pdfa(tab, path)

    def check_pdfa(self, tab=None) -> list[pdfa.Finding] | None:
        tab = tab or self.win.current_tab()
        if tab is None:
            return None
        with _Busy():
            findings = pdfa.check(tab.session.doc)
        note = "Unsaved changes are included." if tab.session.is_dirty else ""
        self.show_report(tab.session.title, findings, note)
        return findings

    # ---------------------------------------------------------------- registration
    def _build_actions(self) -> None:
        win, A = self.win, self.win.action
        win.add_action(M, "Tools", A("&Recognize Text (OCR)…", "scan-text", None, self.ocr_dialog,
                                     tip="Make scanned pages searchable"), perm=MODIFY, separator_before=True)
        win.add_action(M, "Tools", A("Re&duce File Size…", "minimize-2", None, self.reduce_dialog,
                                     tip="Save a smaller copy of this document"))
        win.add_action(M, "Tools", A("Compare &Files…", "git-compare", None, self.compare_dialog,
                                     tip="Compare two PDF documents"), needs_doc=False)

        export_menu = "File/E&xport To"
        win.add_action(M, export_menu, A("&Images…", "image-down", None, self.export_images_dialog,
                                         tip="Export pages as PNG, JPEG or TIFF images"),
                       perm=COPY, separator_before=True)
        win.add_action(M, export_menu, A("&Text…", "file-text", None, lambda: self._export_as(
            "Export to Text", "txt", "Text files (*.txt)", self.export_text), tip="Export the text"), perm=COPY)
        win.add_action(M, export_menu, A("&HTML…", "file-code", None, lambda: self._export_as(
            "Export to HTML", "html", "HTML files (*.html *.htm)", self.export_html), tip="Export as a web page"),
                       perm=COPY)
        win.add_action(M, export_menu, A("&Word Document…", "file-type", None, lambda: self._export_as(
            "Export to Word", "docx", "Word documents (*.docx)", self.export_docx),
            tip="Export as an editable Word document"), perm=COPY)

        create_menu = "File/Create"
        win.add_action(M, create_menu, A("PDF From &Images…", "file-image", None, self.create_from_images_dialog,
                                         tip="Create a PDF from image files"), needs_doc=False,
                       separator_before=True)
        win.add_action(M, create_menu, A("PDF From &Clipboard Image", "clipboard", None, self.create_from_clipboard,
                                         tip="Create a PDF from the image on the clipboard"), needs_doc=False)
        win.add_action(M, create_menu, A("&Blank Document…", "file-plus-2", None, self.create_blank_dialog,
                                         tip="Create a new blank PDF"), needs_doc=False)
        any_office = any(self.office.values())
        apps = ", ".join(a for a, ok in self.office.items() if ok)
        win.add_action(M, create_menu, A("PDF From &Office File…", "file-spreadsheet", None,
                                         self.create_from_office_dialog,
                                         tip=f"Convert a document with Microsoft {apps}" if any_office else OFFICE_TIP),
                       needs_doc=False, enabled_when=lambda _tab: any_office)

        save_pdfa = win.add_action(M, "File", A("Save as PDF/&A…", "archive", None, self.save_pdfa_dialog,
                                                tip="Save an archival PDF/A-2b copy"), perm=COPY)
        win.add_action(M, "Tools", A("Check PDF/A &Conformance", "list-checks", None, self.check_pdfa,
                                     tip=pdfa.CHECK_LABEL))
        self._group_in_file_menu([win.menu(create_menu).menuAction(), win.menu(export_menu).menuAction(), save_pdfa])

    def _group_in_file_menu(self, items) -> None:
        """Menu entries added late land after Exit; show them as one group above Properties."""
        m = self.win.menu("File")
        acts = m.actions()
        anchor = next((a for a in acts if a.text() == "P&roperties…"), None)
        if anchor is None:
            return
        i = acts.index(anchor)
        if i > 0 and acts[i - 1].isSeparator():
            anchor = acts[i - 1]
        for a in items:
            m.removeAction(a)
            m.insertAction(anchor, a)
        m.insertSeparator(items[0])


def register(win) -> None:
    win.convert = ConvertFeature(win)
