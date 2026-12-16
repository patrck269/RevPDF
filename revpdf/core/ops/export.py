"""Export pages to images, plain text, HTML and Word."""
from __future__ import annotations

import html
import os
from typing import Literal

import pymupdf

from revpdf.core.progress import ProgressFn, tick
from revpdf.core.session import CommandError

EXT = {"png": "png", "jpg": "jpg", "tiff": "tif"}
PIL_FORMAT = {"jpg": "JPEG", "tiff": "TIFF"}


def to_images(doc: pymupdf.Document, pnos: list[int], out_dir: str, stem: str,
              fmt: Literal["png", "jpg", "tiff"], dpi: int, progress: ProgressFn | None) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    out: list[str] = []
    total = len(pnos)
    for i, pno in enumerate(pnos):
        tick(progress, i, total)
        pix = doc[pno].get_pixmap(dpi=dpi, alpha=False)
        path = os.path.join(out_dir, f"{stem}_p{pno + 1:04d}.{EXT[fmt]}")
        if fmt == "png":
            pix.save(path)
        elif fmt == "jpg":
            pix.pil_save(path, format="JPEG", quality=90, dpi=(dpi, dpi))
        else:
            pix.pil_save(path, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        out.append(path)
    tick(progress, total, total)
    return out


def to_text(doc: pymupdf.Document, pnos: list[int], path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\f".join(doc[p].get_text() for p in pnos))


def to_html(doc: pymupdf.Document, pnos: list[int], path: str) -> None:
    title = html.escape(doc.metadata.get("title") or os.path.splitext(os.path.basename(path))[0])
    parts = [
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">",
        f"<title>{title}</title>",
        "<style>body{background:#eee;margin:0;padding:16px}"
        "div.page{background:#fff;margin:0 auto 16px auto;box-shadow:0 0 4px #999}</style>",
        "</head><body>",
    ]
    for p in pnos:
        parts.append(f'<div class="page">{doc[p].get_text("html")}</div>')
    parts.append("</body></html>\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def to_docx(pdf_bytes: bytes, path: str, pnos: list[int] | None, progress: ProgressFn | None) -> None:
    """Convert to Word with pdf2docx, page by page so the caller sees progress and can cancel."""
    from pdf2docx import Converter

    cv = Converter(stream=pdf_bytes)
    try:
        settings = cv.default_settings
        settings["raw_exceptions"] = False
        cv.load_pages(pages=pnos).parse_document(**settings)
        todo = [p for p in cv.pages if not p.skip_parsing]
        total = len(todo)
        for i, page in enumerate(todo):
            tick(progress, i, total)
            try:
                page.parse(**settings)
            except Exception:  # pdf2docx skips unparseable pages the same way (ignore_page_error)
                continue
        tick(progress, total, total)
        if not any(p.finalized for p in cv.pages):
            raise CommandError("No page could be converted to Word")
        cv.make_docx(path, **settings)
    finally:
        cv.close()
