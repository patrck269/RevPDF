"""Link annotations. Rects are unrotated PDF space; get_links() reports 'from' in display space."""
from __future__ import annotations

import pymupdf

from revpdf.core import geometry
from revpdf.core.session import ChangeSet, CommandError

_KEYS = {pymupdf.LINK_GOTO: ("page", "to"), pymupdf.LINK_URI: ("uri",), pymupdf.LINK_LAUNCH: ("file",)}


def list_links(page: pymupdf.Page) -> list[dict]:
    """get_links() entries plus 'rect' in unrotated PDF space."""
    out = []
    for ln in page.get_links():
        d = dict(ln)
        d["rect"] = geometry.to_pdf(page, pymupdf.Rect(ln["from"]))
        out.append(d)
    return out


def _link_dict(rect: pymupdf.Rect, target: dict) -> dict:
    kind = target.get("kind")
    if kind not in _KEYS:
        raise CommandError("Unsupported link type")
    d = {"kind": kind, "from": pymupdf.Rect(rect)}
    if kind == pymupdf.LINK_GOTO:
        d["page"] = int(target["page"])
        d["to"] = pymupdf.Point(target.get("to") or (0, 0))
    elif kind == pymupdf.LINK_URI:
        if not target.get("uri"):
            raise CommandError("Enter a web address")
        d["uri"] = target["uri"]
    else:
        if not target.get("file"):
            raise CommandError("Choose a file")
        d["file"] = target["file"]
    return d


def _find(page: pymupdf.Page, xref: int) -> dict:
    for ln in page.get_links():
        if ln.get("xref") == xref:
            return ln
    raise CommandError("The link no longer exists")


def add_link(doc, pno: int, rect: pymupdf.Rect, target: dict) -> ChangeSet:
    page = doc[pno]
    if target.get("kind") == pymupdf.LINK_GOTO and not 0 <= int(target.get("page", -1)) < doc.page_count:
        raise CommandError("The target page does not exist")
    page.insert_link(_link_dict(rect, target))
    return ChangeSet(pages=frozenset({pno}))


def update_link(doc, pno: int, xref: int, rect: pymupdf.Rect, target: dict) -> ChangeSet:
    page = doc[pno]
    page.delete_link(_find(page, xref))
    return add_link(doc, pno, rect, target)


def delete_link(doc, pno: int, xref: int) -> ChangeSet:
    page = doc[pno]
    page.delete_link(_find(page, xref))
    return ChangeSet(pages=frozenset({pno}))
