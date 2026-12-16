"""Bookmarks (outline)."""
from __future__ import annotations

from revpdf.core.session import ChangeSet


def set_toc(doc, entries: list) -> ChangeSet:
    """Replace the outline; entries in get_toc(simple=False) form [lvl, title, page(1-based), dest]."""
    doc.set_toc(entries)
    return ChangeSet(pages=frozenset(), toc=True)
