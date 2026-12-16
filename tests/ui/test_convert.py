"""M8 UI: Convert mode actions driven through ConvertFeature (no modal dialogs)."""
import os

import pymupdf
from PySide6.QtGui import QColor, QGuiApplication, QImage

from revpdf.core.ops import create


def test_ocr_command_is_undoable(win, scanned_pdf):
    tab = win.open_path(scanned_pdf)
    assert win.convert.ocr(tab, [0], "eng", True)
    assert tab.session.doc[0].search_for("INVOICE")
    assert tab.session.can_undo
    tab.session.undo()
    assert not tab.session.doc[0].search_for("INVOICE")


def test_reduce_writes_copy_and_keeps_session(win, sample_pdf, tmp_path):
    tab = win.open_path(sample_pdf)
    out = str(tmp_path / "small.pdf")
    msg = win.convert.reduce_to(tab, "Low", out)
    assert msg and "%" in msg and any("small.pdf" in w for w in win.warnings)
    assert win.current_tab() is not tab and win.current_tab().session.source_path == os.path.abspath(out)
    assert not tab.session.is_dirty and not tab.session.can_undo
    # refuses to overwrite a file that is open in a tab
    assert win.convert.reduce_to(tab, "Low", sample_pdf) is None


def test_compare_tab_against_file(win, sample_pdf, tmp_path):
    other = tmp_path / "other.pdf"
    d = pymupdf.open(sample_pdf)
    d[2].insert_text((72, 200), "extra words here", fontsize=12)
    d.save(other)
    tab = win.open_path(sample_pdf)
    report = win.convert.compare_sources(tab, str(other))
    assert report is not None and report is not tab
    assert "Changed pages: 1" in report.session.doc[0].get_text()
    assert report.session.doc.page_count == 4


def test_export_images_and_text(win, sample_pdf, tmp_path):
    tab = win.open_path(sample_pdf)
    files = win.convert.export_images(tab, [0, 2], str(tmp_path), "x", "png", 72, )
    assert [os.path.basename(f) for f in files] == ["x_p0001.png", "x_p0003.png"]
    assert win.convert.export_text(tab, str(tmp_path / "t.txt"))
    assert "Page 1 alpha" in (tmp_path / "t.txt").read_text(encoding="utf-8")


def test_save_pdfa_opens_result_and_reports(win, sample_pdf, tmp_path):
    tab = win.open_path(sample_pdf)
    findings = win.convert.save_pdfa(tab, str(tmp_path / "a.pdf"))
    assert findings and all(f.ok for f in findings)
    assert win.current_tab().session.source_path == os.path.abspath(tmp_path / "a.pdf")
    assert win.convert.reports[-1].isVisible()
    win.tabs.setCurrentWidget(tab)
    findings = win.convert.check_pdfa()
    assert not findings[1].ok and not findings[2].ok
    assert win.convert.reports[-1].tree.topLevelItemCount() == 9


def test_create_entries(win, qtbot):
    tab = win.convert.create_blank(595, 842, 2)
    assert tab.session.doc.page_count == 2 and not tab.session.source_path
    img = QImage(96, 96, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    QGuiApplication.clipboard().setImage(img)
    tab = win.convert.create_from_clipboard()
    assert tab is not None and len(tab.session.doc[0].get_images()) == 1
    office = next(a for a in win.menu("File/Create").actions() if "Office" in a.text())
    assert office.isEnabled() == any(create.office_available().values())
    if not office.isEnabled():
        assert office.toolTip() == "Requires Microsoft Office"
