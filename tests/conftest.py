import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _isolated_user_data(tmp_path_factory):
    base = tmp_path_factory.mktemp("localappdata")
    os.environ["LOCALAPPDATA"] = str(base)
    os.environ["REVPDF_SETTINGS_INI"] = str(base / "settings.ini")
    yield base


def _black_png(size=40):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, size, size), False)
    pix.clear_with(0)
    return pix.tobytes("png")


def make_sample_doc():
    doc = pymupdf.open()
    for i in range(3):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 72), f"Page {i} alpha beta gamma", fontsize=14)
        if i == 1:
            page.insert_image(pymupdf.Rect(100, 300, 200, 400), stream=_black_png())
    return doc


@pytest.fixture
def sample_pdf(tmp_path):
    p = tmp_path / "sample.pdf"
    doc = make_sample_doc()
    doc.save(p)
    doc.close()
    return str(p)


@pytest.fixture
def rotated_pdf(tmp_path):
    p = tmp_path / "rotated.pdf"
    doc = make_sample_doc()
    doc[0].set_rotation(90)
    doc.save(p)
    doc.close()
    return str(p)


@pytest.fixture
def form_pdf(tmp_path):
    p = tmp_path / "form.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for i, (name, val) in enumerate((("a", "1"), ("b", "2"))):
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.field_name = name
        w.field_value = val
        w.rect = pymupdf.Rect(72, 72 + i * 40, 272, 96 + i * 40)
        page.add_widget(w)
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = "total"
    w.field_value = "3"
    w.rect = pymupdf.Rect(72, 160, 272, 184)
    w.script_calc = 'AFSimple_Calculate("SUM", new Array("a","b"));'
    page.add_widget(w)
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
    w.field_name = "agree"
    w.rect = pymupdf.Rect(72, 200, 90, 218)
    page.add_widget(w)
    doc.save(p)
    doc.close()
    return str(p)


@pytest.fixture
def scanned_pdf(tmp_path):
    p = tmp_path / "scanned.pdf"
    src = pymupdf.open()
    page = src.new_page(width=612, height=792)
    page.insert_text((72, 144), "INVOICE 12345", fontsize=36)
    pix = page.get_pixmap(dpi=200)
    src.close()
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, pixmap=pix)
    doc.save(p)
    doc.close()
    return str(p)


@pytest.fixture
def encrypted_pdf(tmp_path):
    p = tmp_path / "encrypted.pdf"
    doc = make_sample_doc()
    doc.save(
        p,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="u",
        owner_pw="o",
        permissions=pymupdf.PDF_PERM_PRINT,
    )
    doc.close()
    return str(p)
