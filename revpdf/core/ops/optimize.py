"""Reduce file size: downsample/recompress images, subset fonts, compact the file."""
from __future__ import annotations

import pymupdf

from revpdf.core.session import CommandError

# name -> (target dpi, JPEG quality)
PRESETS: dict[str, tuple[int, int]] = {
    "High": (200, 85),
    "Medium": (150, 75),
    "Low": (96, 60),
}


def reduce(data: bytes, *, dpi_target: int, quality: int, subset_fonts: bool = True,
           password: str | None = None) -> bytes:
    """Smaller copy of a PDF. An encrypted input keeps its encryption and passwords."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        if doc.needs_pass and not (password and doc.authenticate(password)):
            raise CommandError("The document is password protected")
        doc.rewrite_images(dpi_threshold=round(dpi_target * 1.5), dpi_target=dpi_target, quality=quality)
        if subset_fonts:
            doc.subset_fonts()
        return doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True,
                           use_objstms=True, clean=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    finally:
        doc.close()


def size_message(before: int, after: int) -> str:
    def mb(n: int) -> str:
        return f"{n / 1048576:.1f} MB" if n >= 104858 else f"{n / 1024:.0f} KB"

    pct = round((1 - after / before) * 100) if before else 0
    word = "smaller" if pct >= 0 else "larger"
    return f"{mb(before)} → {mb(after)} ({abs(pct)}% {word})"
