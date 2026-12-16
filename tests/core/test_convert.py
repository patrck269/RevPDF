"""M8: OCR, reduce, compare, export, create, PDF/A."""
import io

import pymupdf
import pytest

from revpdf import paths
from revpdf.core.ops import compare, create, export, ocr, optimize, pdfa
from revpdf.core.session import CommandError, DocumentSession
from tests.conftest import make_sample_doc


def test_ocr_makes_scanned_page_searchable(scanned_pdf):
    s = DocumentSession.open(scanned_pdf, lambda: None)
    try:
        s.execute("OCR", lambda d: ocr.ocr_pages(d, [0], "eng", str(paths.tessdata_dir()), True, None))
        page = s.doc[0]
        assert page.search_for("INVOICE")
        assert len(page.get_images()) == 1
        # invisible: the text layer adds no ink
        before = pymupdf.open(scanned_pdf)[0].get_pixmap(dpi=36).samples
        assert page.get_pixmap(dpi=36).samples == before
        # skip pages that already have text
        size = s.marks[-1]
        s.execute("OCR", lambda d: ocr.ocr_pages(d, [0], "eng", str(paths.tessdata_dir()), True, None))
        assert s.marks[-1] == size
    finally:
        s.close()


def test_ocr_text_upright_on_rotated_page(tmp_path):
    src = pymupdf.open()
    p = src.new_page(width=612, height=792)
    p.insert_text((72, 144), "INVOICE 12345", fontsize=36)
    pix = p.get_pixmap(dpi=200)
    doc = pymupdf.open()
    page = doc.new_page(width=792, height=612)  # landscape scan shown upright through /Rotate 90
    page.set_rotation(90)
    from revpdf.core.geometry import to_pdf
    page.insert_image(to_pdf(page, pymupdf.Rect(0, 0, 612, 792)), pixmap=pix, rotate=90)
    ocr.ocr_page(page, "eng", str(paths.tessdata_dir()))
    hits = page.search_for("INVOICE")
    assert hits
    from revpdf.core.geometry import to_display
    d = to_display(page, hits[0])
    assert d.width > d.height


def _big_image_pdf() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2000, 2000), False)
    for y in range(0, 2000, 50):  # noisy-ish content so it does not compress to nothing
        pix.set_rect(pymupdf.IRect(0, y, 2000, y + 25), ((y * 7) % 256, (y * 3) % 256, 128))
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(72, 72, 172, 172), stream=pix.tobytes("png"))
    return doc.tobytes()


def test_reduce_downsamples_images():
    data = _big_image_pdf()
    dpi, q = optimize.PRESETS["Medium"]
    out = optimize.reduce(data, dpi_target=dpi, quality=q)
    assert len(out) < len(data)
    d = pymupdf.open(stream=out, filetype="pdf")
    info = d[0].get_image_info(xrefs=True)[0]
    # MuPDF resamples by whole factors: the result is at most the threshold (1.5 x target) dpi
    limit = round(100 / 72 * dpi * 1.5)
    assert info["width"] <= limit and info["height"] <= limit
    assert info["width"] < 2000 / 4


def test_compare_one_changed_word():
    old = make_sample_doc().tobytes()
    doc = make_sample_doc()
    page = doc[0]
    page.add_redact_annot(page.search_for("beta")[0])
    page.apply_redactions()
    page.insert_text((72, 100), "Page 0 alpha DELTA gamma", fontsize=14)
    new = doc.tobytes()
    out = pymupdf.open(stream=compare.compare(old, new, None), filetype="pdf")
    assert out.page_count == 4
    summary = out[0].get_text()
    assert "Changed pages: 1" in summary
    assert "Inserted pages: 0" in summary and "Deleted pages: 0" in summary

    def count(page, color):
        return sum(1 for d in page.get_drawings() if d.get("fill") and
                   all(abs(a - b) < 0.01 for a, b in zip(d["fill"], color)))

    assert count(out[1], compare.RED) == 1
    assert count(out[1], compare.GREEN) == 1
    assert count(out[2], compare.RED) == 0 and count(out[2], compare.GREEN) == 0


def test_compare_inserted_page():
    old = make_sample_doc().tobytes()
    doc = make_sample_doc()
    p = doc.new_page(1, width=612, height=792)
    p.insert_text((72, 72), "Something entirely different here", fontsize=14)
    out = pymupdf.open(stream=compare.compare(old, doc.tobytes(), None), filetype="pdf")
    assert "Inserted pages: 1" in out[0].get_text()
    assert "Changed pages: 0" in out[0].get_text()
    assert "Inserted page" in out[2].get_text()


def test_export_png(sample_pdf, tmp_path):
    doc = pymupdf.open(sample_pdf)
    files = export.to_images(doc, [0, 1, 2], str(tmp_path), "s", "png", 150, None)
    assert len(files) == 3
    for f in files:
        assert pymupdf.Pixmap(f).width == round(612 * 150 / 72)


def test_export_jpg_tiff(sample_pdf, tmp_path):
    from PIL import Image

    doc = pymupdf.open(sample_pdf)
    for fmt, pil in (("jpg", "JPEG"), ("tiff", "TIFF")):
        [f] = export.to_images(doc, [1], str(tmp_path), "s", fmt, 72, None)
        with Image.open(f) as im:
            assert im.format == pil and im.size == (612, 792)


def test_export_cancel(sample_pdf, tmp_path):
    doc = pymupdf.open(sample_pdf)
    with pytest.raises(CommandError, match="Cancelled"):
        export.to_images(doc, [0, 1, 2], str(tmp_path), "s", "png", 72, lambda d, t: d < 1)


def test_export_text_html(sample_pdf, tmp_path):
    doc = pymupdf.open(sample_pdf)
    export.to_text(doc, [0, 2], str(tmp_path / "a.txt"))
    txt = (tmp_path / "a.txt").read_text(encoding="utf-8")
    assert "Page 0 alpha" in txt and "Page 2 alpha" in txt and "\f" in txt and "Page 1" not in txt
    export.to_html(doc, [1], str(tmp_path / "a.html"))
    html = (tmp_path / "a.html").read_text(encoding="utf-8")
    assert 'charset="utf-8"' in html and "Page 1" in html and 'class="page"' in html


def test_export_docx(sample_pdf, tmp_path):
    import docx

    out = tmp_path / "a.docx"
    export.to_docx(open(sample_pdf, "rb").read(), str(out), None, None)
    text = "\n".join(p.text for p in docx.Document(str(out)).paragraphs)
    assert "alpha" in text


def _png(path, w, h, color, dpi=None):
    from PIL import Image

    im = Image.new("RGB", (w, h), color)
    im.save(path, dpi=dpi) if dpi else im.save(path)
    return str(path)


def test_from_images(tmp_path):
    a = _png(tmp_path / "a.png", 300, 150, (255, 0, 0), dpi=(150, 150))
    b = _png(tmp_path / "b.png", 96, 192, (0, 0, 255))
    d = pymupdf.open(stream=create.from_images([a, b], None), filetype="pdf")
    assert d.page_count == 2
    assert d[0].rect.width == pytest.approx(144, abs=0.5) and d[0].rect.height == pytest.approx(72, abs=0.5)
    assert d[1].rect.width == pytest.approx(72, abs=0.5)
    d = pymupdf.open(stream=create.from_images([a, b], (612, 792), margin=36), filetype="pdf")
    assert d.page_count == 2 and d[0].rect.width == 612
    r = d[0].get_image_info()[0]["bbox"]
    assert r[0] == pytest.approx(36, abs=0.5) and r[2] == pytest.approx(576, abs=0.5)


def test_blank_and_clipboard(qapp):
    from PySide6.QtGui import QColor, QImage

    d = pymupdf.open(stream=create.blank(595, 842, 3), filetype="pdf")
    assert d.page_count == 3 and d[0].rect.width == 595
    img = QImage(192, 96, QImage.Format.Format_RGB32)
    img.fill(QColor("green"))
    img.setDotsPerMeterX(3780)
    img.setDotsPerMeterY(3780)
    d = pymupdf.open(stream=create.from_clipboard_image(img), filetype="pdf")
    assert d.page_count == 1 and d[0].rect.width == pytest.approx(144, abs=0.5)
    assert len(d[0].get_images()) == 1


@pytest.mark.skipif(not create.office_available().get("Word"), reason="Word is not registered")
def test_office_to_pdf(tmp_path):
    import docx

    src = tmp_path / "hello.docx"
    d = docx.Document()
    d.add_paragraph("hello office")
    d.save(str(src))
    out = tmp_path / "hello.pdf"
    create.office_to_pdf(str(src), str(out))
    assert "hello office" in pymupdf.open(str(out))[0].get_text()


def test_pdfa_convert_and_check(sample_pdf, tmp_path):
    findings = pdfa.check(pymupdf.open(sample_pdf))
    assert len(findings) == 9
    assert not findings[1].ok and not findings[2].ok
    out = tmp_path / "a.pdf"
    pdfa.convert(sample_pdf, str(out), title="Sample (test)")
    doc = pymupdf.open(str(out))
    findings = pdfa.check(doc)
    assert all(f.ok for f in findings), [f for f in findings if not f.ok]
    assert doc.metadata["title"] == "Sample (test)"
    assert "Page 1 alpha" in doc[1].get_text()


def test_pdfa_encrypted_input(encrypted_pdf, tmp_path):
    out = tmp_path / "a.pdf"
    with pytest.raises(CommandError):
        pdfa.convert(encrypted_pdf, str(out), title="x")
    pdfa.convert(encrypted_pdf, str(out), title="Ünïcode title", password="o")
    doc = pymupdf.open(str(out))
    assert not doc.needs_pass and all(f.ok for f in pdfa.check(doc))
    assert doc.metadata["title"] == "Ünïcode title"


def test_pdfa_check_flags_javascript_and_annots(sample_pdf):
    doc = pymupdf.open(sample_pdf)
    doc.set_metadata({})
    page = doc[0]
    annot = page.add_text_annot((300, 300), "note")
    annot.set_flags(0)
    annot.update()
    doc.embfile_add("x.txt", b"hi")
    js = doc.get_new_xref()
    doc.update_object(js, "<< /S /JavaScript /JS (app.alert(1)) >>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{js} 0 R")
    f = {x.rule[0]: x for x in pdfa.check(doc)}
    assert not f["5"].ok and not f["6"].ok and not f["7"].ok
