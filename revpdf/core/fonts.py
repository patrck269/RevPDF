"""Windows font lookup: map PDF font names to installed font files.

Embedded subset fonts cannot be reused for new glyphs, so edited text is set
with the same-named system font, or a generic face when it is not installed.
"""
from __future__ import annotations

import os
import re
import winreg
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import pymupdf

Generic = Literal["sans-serif", "serif", "monospace"]

_REG_PATH = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
_TYPE_SUFFIX = re.compile(r"\s*\((TrueType|OpenType|All res|VGA res|[^)]*)\)\s*$", re.I)
_SUBSET = re.compile(r"^[A-Z]{6}\+")
_STYLE_WORDS = {"bold", "italic", "oblique", "regular"}
# PDF standard-14 and common PostScript names -> installed Windows family
_ALIASES = {
    "helvetica": "arial",
    "helv": "arial",
    "arialmt": "arial",
    "times": "times new roman",
    "timesroman": "times new roman",
    "times roman": "times new roman",
    "times new roman ps": "times new roman",
    "tiro": "times new roman",
    "courier": "courier new",
    "courier new ps": "courier new",
    "cour": "courier new",
    "symbol": "symbol",
    "zapf dingbats": "wingdings",
    "zapfdingbats": "wingdings",
}
_GENERIC_FACE = {"sans-serif": "Arial", "serif": "Times New Roman", "monospace": "Courier New"}


@dataclass(frozen=True)
class FontFace:
    css_family: str
    path: str | None
    generic: Generic
    bold: bool = False
    italic: bool = False

    @property
    def qt_family(self) -> str:
        """Family name to show in Qt widgets (generic faces map to a stock Windows font)."""
        return self.css_family if self.path else _GENERIC_FACE[self.generic]


def _parse_value_name(name: str) -> list[tuple[str, bool, bool]]:
    """'Arial Bold Italic (TrueType)' -> [('Arial', True, True)]; '&' joins TTC families."""
    name = _TYPE_SUFFIX.sub("", name).strip()
    out = []
    for part in name.split("&"):
        words = part.split()
        bold = italic = False
        while words and words[-1].lower() in _STYLE_WORDS:
            w = words.pop().lower()
            bold |= w == "bold"
            italic |= w in ("italic", "oblique")
        if words:
            out.append((" ".join(words), bold, italic))
    return out


class FontIndex:
    """Installed fonts from HKLM and HKCU: (family_lower, bold, italic) -> path."""

    def __init__(self, entries: dict[tuple[str, bool, bool], str] | None = None,
                 names: dict[str, str] | None = None):
        self.faces: dict[tuple[str, bool, bool], str] = entries or {}
        self.names: dict[str, str] = names or {}  # family_lower -> display family
        if entries is None:
            self._load()

    def _load(self) -> None:
        sys_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = winreg.OpenKey(root, _REG_PATH)
            except OSError:
                continue
            with key:
                i = 0
                while True:
                    try:
                        name, value, _t = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    i += 1
                    if not isinstance(value, str) or not value.lower().endswith((".ttf", ".ttc", ".otf")):
                        continue
                    path = value if os.path.isabs(value) else os.path.join(sys_dir, value)
                    for fam, bold, italic in _parse_value_name(name):
                        k = (fam.lower(), bold, italic)
                        self.faces.setdefault(k, path)
                        self.names.setdefault(fam.lower(), fam)

    def families(self) -> list[str]:
        return sorted(self.names.values(), key=str.lower)

    def lookup(self, family: str, bold: bool, italic: bool) -> tuple[str, str, bool, bool] | None:
        """(display family, path, bold, italic) of the closest installed style, or None."""
        fam = family.lower()
        if fam not in self.names:
            return None
        for b, i in ((bold, italic), (bold, False), (False, italic), (False, False), (True, False), (True, True)):
            p = self.faces.get((fam, b, i))
            if p:
                return self.names[fam], p, b, i
        return None

    def resolve(self, pdf_font_name: str, flags: int = 0) -> FontFace:
        base, style = _split_name(pdf_font_name)
        low = style.lower()
        bold = bool(flags & pymupdf.TEXT_FONT_BOLD) or any(w in low for w in ("bold", "black", "heavy", "semibold"))
        italic = bool(flags & pymupdf.TEXT_FONT_ITALIC) or "italic" in low or "oblique" in low
        generic = _generic(base, flags)
        for cand in _candidates(base):
            hit = self.lookup(_ALIASES.get(cand, cand), bold, italic)
            if hit:
                fam, path, b, i = hit
                return FontFace(fam, path, generic, b, i)
        return FontFace(generic, None, generic, bold, italic)


def _split_name(name: str) -> tuple[str, str]:
    name = _SUBSET.sub("", name.strip())
    base, style = name, ""
    for sep in (",", "-"):
        if sep in base:
            base, style = base.split(sep, 1)
            break
    for suf in ("PSMT", "MT", "PS"):
        if base.endswith(suf) and len(base) > len(suf):
            base = base[: -len(suf)]
            break
    for suf in ("PSMT", "MT", "PS"):
        if style.endswith(suf):
            style = style[: -len(suf)]
            break
    # trailing style words as separate words ("Arial Regular", "Times New Roman Bold Italic")
    words = base.split()
    while len(words) > 1 and words[-1].lower() in _STYLE_WORDS:
        style = words.pop() + style
    base = " ".join(words)
    # trailing style words glued to the name ("ArialBold", "TimesNewRomanItalic")
    m = re.match(r"^(.*?)(Bold|Italic|Oblique|BoldItalic|BoldOblique)+$", base)
    if m and m.group(1):
        style = base[len(m.group(1)):] + style
        base = m.group(1)
    return base, style


def _candidates(base: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", base).strip()
    out = []
    for c in (base, spaced, spaced.replace(" ", "")):
        c = c.replace("_", " ").lower().strip()
        if c and c not in out:
            out.append(c)
    return out


def _generic(base: str, flags: int) -> Generic:
    low = base.lower()
    if flags & pymupdf.TEXT_FONT_MONOSPACED or "courier" in low or "mono" in low or "consol" in low:
        return "monospace"
    if flags & pymupdf.TEXT_FONT_SERIFED or "times" in low or "serif" in low and "sans" not in low \
            or "roman" in low or "georgia" in low or "garamond" in low or "cambria" in low:
        return "serif"
    return "sans-serif"


@lru_cache(maxsize=1)
def font_index() -> FontIndex:
    return FontIndex()


def resolve(pdf_font_name: str, flags: int = 0) -> FontFace:
    return font_index().resolve(pdf_font_name, flags)
