"""Create PDFs from images, the clipboard, blank pages and Microsoft Office files."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pymupdf

from revpdf.core.session import CommandError

DEFAULT_DPI = 96
WORD_EXT = {".doc", ".docx", ".rtf", ".odt", ".txt"}
EXCEL_EXT = {".xls", ".xlsx", ".csv"}
POWERPOINT_EXT = {".ppt", ".pptx"}
OFFICE_FILTER = ("Office files (*.doc *.docx *.rtf *.odt *.txt *.xls *.xlsx *.csv *.ppt *.pptx);;"
                 "All files (*)")


def _image_frames(path: str) -> list[tuple[bytes, float, float]]:
    """(image bytes for insert_image, width pt, height pt) per frame of an image file."""
    from PIL import Image, ImageSequence

    with Image.open(path) as im:
        n = getattr(im, "n_frames", 1)
        fmt = im.format
        frames = []
        for frame in ImageSequence.Iterator(im):
            dpi = frame.info.get("dpi") or im.info.get("dpi") or (DEFAULT_DPI, DEFAULT_DPI)
            xd, yd = (float(dpi[0]) or DEFAULT_DPI), (float(dpi[1]) or DEFAULT_DPI)
            if xd < 10 or yd < 10:  # bogus resolution tags
                xd = yd = DEFAULT_DPI
            w_pt, h_pt = frame.width * 72 / xd, frame.height * 72 / yd
            if n == 1 and fmt in ("JPEG", "PNG"):
                data = Path(path).read_bytes()  # embed as-is: no re-encoding
            else:
                buf = io.BytesIO()
                f = frame.convert("RGBA" if frame.mode in ("RGBA", "LA", "P", "PA") else "RGB")
                f.save(buf, "PNG")
                data = buf.getvalue()
            frames.append((data, w_pt, h_pt))
        return frames


def from_images(paths: list[str], page_size: tuple[float, float] | None, margin: float = 0) -> bytes:
    """One page per image (per frame for multi-page TIFF/GIF).

    page_size None: each page has the image's physical size (its DPI, default 96) plus margins.
    Otherwise the image is fitted, centred, inside the page minus margins.
    """
    if not paths:
        raise CommandError("No images selected")
    doc = pymupdf.open()
    try:
        for path in paths:
            try:
                frames = _image_frames(path)
            except Exception as e:
                raise CommandError(f"Cannot read image {os.path.basename(path)}: {e}") from e
            for data, w_pt, h_pt in frames:
                if page_size is None:
                    page = doc.new_page(width=w_pt + 2 * margin, height=h_pt + 2 * margin)
                else:
                    page = doc.new_page(width=page_size[0], height=page_size[1])
                area = page.rect + (margin, margin, -margin, -margin)
                if area.is_empty:
                    raise CommandError("The margins leave no room for the image")
                page.insert_image(area, stream=data, keep_proportion=True)
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


def blank(width: float, height: float, count: int) -> bytes:
    doc = pymupdf.open()
    try:
        for _ in range(max(1, count)):
            doc.new_page(width=width, height=height)
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


def from_clipboard_image(qimage) -> bytes:
    """QImage -> one-page PDF at the image's physical size (96 dpi when unknown)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    if qimage is None or qimage.isNull():
        raise CommandError("The clipboard does not contain an image")
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    qimage.save(buf, "PNG")
    buf.close()
    dpm = qimage.dotsPerMeterX()
    dpi = dpm * 0.0254 if dpm > 0 else DEFAULT_DPI
    if dpi < 10:
        dpi = DEFAULT_DPI
    w_pt, h_pt = qimage.width() * 72 / dpi, qimage.height() * 72 / dpi
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=w_pt, height=h_pt)
        page.insert_image(page.rect, stream=bytes(ba), keep_proportion=True)
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


def office_available() -> dict[str, bool]:
    import winreg

    out = {}
    for app in ("Word", "Excel", "PowerPoint"):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{app}.Application\CLSID"))
            out[app] = True
        except OSError:
            out[app] = False
    return out


def office_app_for(path: str) -> str | None:
    ext = Path(path).suffix.lower()
    if ext in WORD_EXT:
        return "Word"
    if ext in EXCEL_EXT:
        return "Excel"
    if ext in POWERPOINT_EXT:
        return "PowerPoint"
    return None


def office_to_pdf(path: str, out_path: str) -> None:
    """Convert an Office document with the installed Microsoft Office application (COM)."""
    import pythoncom
    import pywintypes
    import win32com.client

    app_name = office_app_for(path)
    if app_name is None:
        raise CommandError(f"{os.path.basename(path)} is not a Word, Excel or PowerPoint file")
    if not office_available().get(app_name):
        raise CommandError(f"Converting {os.path.basename(path)} requires Microsoft {app_name}")
    src = os.path.abspath(path)
    dst = os.path.abspath(out_path)
    # The GUI thread keeps COM initialised; the apartment is never torn down while
    # Python still holds proxies (a late release after CoUninitialize crashes).
    pythoncom.CoInitialize()
    app = win32com.client.DispatchEx(f"{app_name}.Application")
    try:
        if app_name == "Word":
            app.Visible = False
            app.DisplayAlerts = 0
            d = app.Documents.Open(src, ReadOnly=True, AddToRecentFiles=False)
            try:
                d.ExportAsFixedFormat(dst, 17)
            finally:
                d.Close(False)
        elif app_name == "Excel":
            app.Visible = False
            app.DisplayAlerts = False
            wb = app.Workbooks.Open(src, ReadOnly=True)
            try:
                wb.ExportAsFixedFormat(0, dst)
            finally:
                wb.Close(False)
        else:
            pres = app.Presentations.Open(src, ReadOnly=True, WithWindow=False)
            try:
                pres.SaveAs(dst, 32)
            finally:
                pres.Close()
    except pywintypes.com_error as e:
        detail = e.excepinfo[2] if e.excepinfo and e.excepinfo[2] else str(e)
        raise CommandError(f"{app_name} could not convert {os.path.basename(path)}: {detail}") from e
    finally:
        app.Quit()
    if not os.path.exists(dst):
        raise CommandError(f"{app_name} did not produce a PDF for {os.path.basename(path)}")
