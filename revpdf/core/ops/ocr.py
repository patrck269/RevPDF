"""OCR: add an invisible, searchable text layer using the Tesseract engine built into PyMuPDF."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pymupdf

from revpdf.core.geometry import to_display, to_pdf
from revpdf.core.progress import ProgressFn, tick
from revpdf.core.session import ChangeSet, CommandError

ARIAL = "C:/Windows/Fonts/arial.ttf"


def languages(tessdata: str) -> list[str]:
    """Installed OCR languages: the *.traineddata stems in the tessdata folder."""
    return sorted(p.stem for p in Path(tessdata).glob("*.traineddata"))


@lru_cache(maxsize=None)
def _font(name: str) -> pymupdf.Font:
    return pymupdf.Font(fontfile=ARIAL) if name == "rvarial" else pymupdf.Font(name)


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3000 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xFF00 <= o <= 0xFFEF


def _font_for(word: str) -> str:
    if all(ord(c) <= 0xFF for c in word):
        return "helv"
    if any(_is_cjk(c) for c in word):
        return "china-s"
    return "rvarial"


def _word_fontsize(word: str, fontname: str, width: float) -> float:
    if fontname == "helv":
        unit = pymupdf.get_text_length(word, "helv", 1)
    else:
        unit = _font(fontname).text_length(word, 1)
    if unit <= 0:
        return 2.0
    return min(max(width / unit, 2.0), 200.0)


def ocr_page(page: pymupdf.Page, language: str, tessdata: str) -> int:
    """OCR one page and write its words as invisible text. Returns the number of words added."""
    try:
        tp = page.get_textpage_ocr(flags=0, language=language, dpi=300, full=True, tessdata=tessdata)
    except Exception as e:  # missing language data or engine failure
        raise CommandError(f"OCR failed on page {page.number + 1}: {e}") from e
    count = 0
    for x0, y0, x1, y1, word, *_ in page.get_text("words", textpage=tp):
        word = word.strip()
        if not word:
            continue
        # Word boxes are in unrotated PDF space; size and place the text in display space so it
        # runs the same way as the recognised (upright) text, then map back.
        box = to_display(page, pymupdf.Rect(x0, y0, x1, y1))
        fontname = _font_for(word)
        fs = _word_fontsize(word, fontname, box.width)
        origin = to_pdf(page, pymupdf.Point(box.x0, box.y1 - 0.2 * box.height))
        kwargs = {"fontfile": ARIAL} if fontname == "rvarial" else {}
        page.insert_text(origin, word, fontname=fontname, fontsize=fs, render_mode=3,
                         rotate=page.rotation, **kwargs)
        count += 1
    return count


def ocr_pages(doc: pymupdf.Document, pnos: list[int], language: str, tessdata: str,
              skip_text_pages: bool, progress: ProgressFn | None) -> ChangeSet:
    total = len(pnos)
    done: set[int] = set()
    for i, pno in enumerate(pnos):
        tick(progress, i, total)
        page = doc[pno]
        if skip_text_pages and page.get_text().strip():
            continue
        if ocr_page(page, language, tessdata):
            done.add(pno)
    tick(progress, total, total)
    return ChangeSet(pages=frozenset(done))
