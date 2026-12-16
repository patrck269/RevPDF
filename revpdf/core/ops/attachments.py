"""Document-level file attachments (embedded files)."""
from __future__ import annotations

import builtins
import os

from revpdf.core.session import ChangeSet, CommandError

_NONE = ChangeSet(pages=frozenset())


def unique_name(doc, name: str) -> str:
    names = set(doc.embfile_names())
    if name not in names:
        return name
    stem, ext = os.path.splitext(name)
    n = 2
    while f"{stem} ({n}){ext}" in names:
        n += 1
    return f"{stem} ({n}){ext}"


def add(doc, path: str, desc: str | None = None) -> ChangeSet:
    with open(path, "rb") as f:
        data = f.read()
    base = os.path.basename(path)
    doc.embfile_add(unique_name(doc, base), data, filename=base, ufilename=base, desc=desc)
    return _NONE


def delete(doc, name: str) -> ChangeSet:
    if name not in doc.embfile_names():
        raise CommandError(f"No attachment named {name}")
    doc.embfile_del(name)
    return _NONE


def get(doc, name: str) -> bytes:
    return doc.embfile_get(name)


def list(doc) -> builtins.list[dict]:  # noqa: A001 - name fixed by the plan
    """embfile_info() per attachment: name, filename, ufilename, desc, size, length, creationDate, modDate."""
    return [doc.embfile_info(n) for n in doc.embfile_names()]
