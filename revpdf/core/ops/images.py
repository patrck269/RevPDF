"""Page image operations: list, add, remove, move/resize/rotate, replace, extract."""
from __future__ import annotations

import math
from dataclasses import dataclass

import pymupdf

from revpdf.core.session import ChangeSet, CommandError


@dataclass
class ImageInfo:
    xref: int
    rect: pymupdf.Rect  # unrotated PDF space (bounding box of the placement)
    rotation: int = 0   # insert_image rotate value of this placement (0/90/180/270)


def _rotation(transform) -> int:
    a, b = transform[0], transform[1]
    return int(round(math.degrees(math.atan2(-b, a)) / 90.0)) * 90 % 360


def list_images(page: pymupdf.Page) -> list[ImageInfo]:
    out = []
    for info in page.get_image_info(xrefs=True):
        xref = info.get("xref", 0)
        if not xref:
            continue
        r = pymupdf.Rect(info["bbox"])
        if r.is_empty or r.is_infinite:
            continue
        out.append(ImageInfo(xref, r, _rotation(info["transform"])))
    return out


def _source(path_or_bytes) -> dict:
    return {"stream": path_or_bytes} if isinstance(path_or_bytes, (bytes, bytearray)) else {"filename": path_or_bytes}


def add_image(doc, pno: int, rect: pymupdf.Rect, path_or_bytes, rotate: int = 0) -> ChangeSet:
    page = doc[pno]
    page.insert_image(pymupdf.Rect(rect), keep_proportion=False, rotate=rotate, **_source(path_or_bytes))
    return ChangeSet(pages=frozenset({pno}))


def _remove(page: pymupdf.Page, rect: pymupdf.Rect) -> None:
    page.add_redact_annot(pymupdf.Rect(rect) + (1, 1, -1, -1), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_NONE)


def remove_image(doc, pno: int, rect: pymupdf.Rect) -> ChangeSet:
    _remove(doc[pno], rect)
    return ChangeSet(pages=frozenset({pno}))


def transform_image(doc, pno: int, xref: int, old_rect: pymupdf.Rect, new_rect: pymupdf.Rect,
                    rotate: int = 0) -> ChangeSet:
    """Move/resize/rotate one placement, reusing the image xref (no re-encoding); drawn on top."""
    page = doc[pno]
    if pymupdf.Rect(new_rect).is_empty:
        raise CommandError("The image would be empty")
    _remove(page, old_rect)
    page.insert_image(pymupdf.Rect(new_rect), xref=xref, keep_proportion=False, rotate=rotate % 360)
    return ChangeSet(pages=frozenset({pno}))


def replace_image(doc, pno: int, xref: int, path: str) -> ChangeSet:
    """Swap the image data; affects every placement of that image in the document."""
    doc[pno].replace_image(xref, filename=path)
    return ChangeSet(pages=None)


def extract_image(doc, xref: int) -> tuple[bytes, str]:
    info = doc.extract_image(xref)
    if not info:
        raise CommandError("The image cannot be extracted")
    return info["image"], info["ext"]
