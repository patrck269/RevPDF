"""The only display <-> PDF coordinate conversion in RevPDF.

PyMuPDF page geometry is in unrotated page space. Display space is the page as
shown, with /Rotate applied. Every op takes unrotated (PDF) coordinates.
"""
from __future__ import annotations

import pymupdf


def _apply(obj, m: pymupdf.Matrix):
    out = obj * m
    if isinstance(out, pymupdf.Rect):
        out.normalize()
    return out


def to_display(page: pymupdf.Page, obj):
    """Point/Rect/Quad in unrotated PDF space -> display space."""
    return _apply(obj, page.rotation_matrix)


def to_pdf(page: pymupdf.Page, obj):
    """Point/Rect/Quad in display space -> unrotated PDF space."""
    return _apply(obj, page.derotation_matrix)
