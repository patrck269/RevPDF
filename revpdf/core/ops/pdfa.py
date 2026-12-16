"""PDF/A-2b conversion (bundled Ghostscript) and a built-in conformance rule subset."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from revpdf import paths
from revpdf.core.progress import ProgressFn, tick
from revpdf.core.session import CommandError

ICC_PROFILE = "C:/Windows/System32/spool/drivers/color/sRGB Color Space Profile.icm"
CHECK_LABEL = "PDF/A-2b check (built-in rule subset, not an ISO-certified validator)"
_REF = re.compile(r"(\d+)\s+\d+\s+R")
_JS_ACTION = re.compile(r"/S\s*/JavaScript\b")


@dataclass(frozen=True)
class Finding:
    rule: str
    ok: bool
    detail: str


def _ps_string(text: str) -> str:
    """Body of a PostScript (...) string; non-ASCII text becomes UTF-16BE with BOM as octal escapes."""
    if text.isascii():
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\r", " ").replace("\n", " ")
    data = b"\xfe\xff" + text.encode("utf-16-be")
    return "".join(f"\\{b:03o}" for b in data)


def _write_def(path: str, title: str) -> None:
    tmpl = Path(paths.resource_path("PDFA_def.ps.tmpl")).read_text(encoding="ascii")
    body = tmpl.replace("@ICC@", _ps_string(ICC_PROFILE)).replace("@TITLE@", _ps_string(title))
    Path(path).write_text(body, encoding="ascii")


def convert(in_path: str, out_path: str, *, title: str, password: str | None = None,
            progress: ProgressFn | None = None) -> None:
    """Convert in_path to PDF/A-2b at out_path. Encrypted input is converted from a decrypted copy.

    progress(0, 0) is called while Ghostscript runs; returning False kills it (CommandError "Cancelled").
    """
    gs = paths.gs_exe()
    if not os.path.isfile(gs):
        raise CommandError("Ghostscript is missing from this installation")
    if not os.path.isfile(ICC_PROFILE):
        raise CommandError(f"The sRGB colour profile is missing: {ICC_PROFILE}")
    with tempfile.TemporaryDirectory(prefix="revpdf-pdfa-") as tmp:
        src = os.path.abspath(in_path)
        doc = pymupdf.open(src)
        try:
            if doc.needs_pass and not (password and doc.authenticate(password)):
                raise CommandError("The document is password protected")
            if (doc.metadata or {}).get("encryption"):
                src = os.path.join(tmp, "decrypted.pdf")
                doc.save(src, garbage=1, encryption=pymupdf.PDF_ENCRYPT_NONE)
        finally:
            doc.close()
        def_ps = os.path.join(tmp, "PDFA_def.ps")
        _write_def(def_ps, title)
        out = os.path.abspath(out_path)
        tmp_out = os.path.join(tmp, "out.pdf")
        args = [gs, "-dPDFA=2", "-dBATCH", "-dNOPAUSE", "-dNOOUTERSAVE", "-dPDFACompatibilityPolicy=1",
                "-sColorConversionStrategy=RGB", "-sDEVICE=pdfwrite", f"--permit-file-read={ICC_PROFILE}",
                f"-sOutputFile={tmp_out}", def_ps, src]
        log_path = os.path.join(tmp, "gs.log")
        with open(log_path, "wb") as log:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=tmp,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                while True:
                    try:
                        proc.wait(timeout=0.05)
                        break
                    except subprocess.TimeoutExpired:
                        tick(progress, 0, 0)
            except BaseException:
                proc.kill()
                proc.wait()
                raise
        if proc.returncode != 0 or not os.path.isfile(tmp_out):
            err = Path(log_path).read_bytes().decode("utf-8", "replace").strip()
            raise CommandError(err[-400:] or f"Ghostscript failed with exit code {proc.returncode}")
        shutil.move(tmp_out, out)


# ---------------------------------------------------------------------------- check

def _resolved_text(doc: pymupdf.Document, xref: int, key: str) -> str | None:
    """Value of key in object xref as PDF source text, following one indirect reference."""
    kind, val = doc.xref_get_key(xref, key)
    if kind == "null":
        return None
    if kind == "xref":
        return doc.xref_object(int(val.split()[0]), compressed=True)
    return val


def _refs(text: str | None) -> list[int]:
    return [int(n) for n in _REF.findall(text or "")]


def _font_embedded(doc: pymupdf.Document, fxref: int, cache: dict[int, bool]) -> bool:
    if fxref in cache:
        return cache[fxref]
    subtype = doc.xref_get_key(fxref, "Subtype")[1]
    ok = True
    if subtype != "/Type3":
        target = fxref
        if subtype == "/Type0":
            desc = _refs(_resolved_text(doc, fxref, "DescendantFonts"))
            target = desc[0] if desc else 0
        fd = _refs(doc.xref_get_key(target, "FontDescriptor")[1]) if target else []
        ok = bool(fd) and any(doc.xref_get_key(fd[0], k)[0] != "null" for k in ("FontFile", "FontFile2", "FontFile3"))
    cache[fxref] = ok
    return ok


def _short(items: list[str], limit: int = 6) -> str:
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def check(doc: pymupdf.Document) -> list[Finding]:
    out: list[Finding] = []
    cat = doc.pdf_catalog()

    enc = (doc.metadata or {}).get("encryption")
    out.append(Finding("1. Not encrypted", not enc, f"Encrypted ({enc})" if enc else "No encryption"))

    xmp = doc.get_xml_metadata() or ""
    has_id = "pdfaid:part" in xmp and "pdfaid:conformance" in xmp
    part = re.search(r"pdfaid:part\W{1,3}(\d)", xmp)
    conf = re.search(r"pdfaid:conformance\W{1,3}([ABUabu])", xmp)
    detail = (f"Declares PDF/A-{part.group(1) if part else '?'}{(conf.group(1).lower() if conf else '?')}"
              if has_id else "XMP metadata has no PDF/A identification (pdfaid:part / pdfaid:conformance)")
    out.append(Finding("2. XMP metadata declares PDF/A", has_id, detail))

    oi_text = _resolved_text(doc, cat, "OutputIntents")
    profile_ok = False
    if oi_text:
        texts = [oi_text] + [doc.xref_object(r, compressed=True) for r in _refs(oi_text)]
        for t in texts:
            m = re.search(r"/DestOutputProfile\s+(\d+)\s+\d+\s+R", t)
            if m and doc.xref_is_stream(int(m.group(1))):
                profile_ok = True
                break
    out.append(Finding("3. Output intent with an ICC profile", profile_ok,
                       "Catalog has /OutputIntents with a /DestOutputProfile stream" if profile_ok
                       else "Catalog has no /OutputIntents with a /DestOutputProfile stream"))

    cache: dict[int, bool] = {}
    missing: dict[str, None] = {}
    for pno in range(doc.page_count):
        for f in doc.get_page_fonts(pno):
            if f[0] and not _font_embedded(doc, f[0], cache):
                missing[f[3] or f[4] or f"xref {f[0]}"] = None
    out.append(Finding("4. All fonts embedded", not missing,
                       "Not embedded: " + _short(list(missing)) if missing else "Every font is embedded"))

    js: list[str] = []
    names = _resolved_text(doc, cat, "Names")
    if names and "/JavaScript" in names:
        js.append("document JavaScript name tree")
    for key in ("OpenAction", "AA"):
        t = _resolved_text(doc, cat, key)
        if t and (_JS_ACTION.search(t) or any(_JS_ACTION.search(doc.xref_object(r, compressed=True))
                                               for r in _refs(t) if 0 < r < doc.xref_length())):
            js.append(f"catalog /{key}")
    js_objs = []
    for x in range(1, doc.xref_length()):
        try:
            if not doc.xref_is_stream(x) and _JS_ACTION.search(doc.xref_object(x, compressed=True)):
                js_objs.append(str(x))
        except Exception:  # free or broken object
            continue
    if js_objs:
        js.append("JavaScript actions in objects " + _short(js_objs))
    out.append(Finding("5. No JavaScript", not js, "; ".join(js) if js else "No JavaScript found"))

    emb = doc.embfile_count()
    attach = 0
    for page in doc:
        attach += sum(1 for _x, t, _id in page.annot_xrefs() if t == pymupdf.PDF_ANNOT_FILE_ATTACHMENT)
    parts = []
    if emb:
        parts.append(f"{emb} embedded file(s)")
    if attach:
        parts.append(f"{attach} file attachment annotation(s)")
    out.append(Finding("6. No embedded files", not parts, ", ".join(parts) if parts else "No embedded files"))

    bad_annots: list[str] = []
    for page in doc:
        for x, t, _id in page.annot_xrefs():
            if t == pymupdf.PDF_ANNOT_POPUP:
                continue
            kind, flags = doc.xref_get_key(x, "F")
            printable = kind == "int" and bool(int(flags) & pymupdf.PDF_ANNOT_IS_PRINT)
            has_ap = t == pymupdf.PDF_ANNOT_LINK or doc.xref_get_key(x, "AP")[0] != "null"
            if not (printable and has_ap):
                why = [w for w, bad in (("no appearance", not has_ap), ("not printable", not printable)) if bad]
                bad_annots.append(f"page {page.number + 1} xref {x} ({', '.join(why)})")
    out.append(Finding("7. Annotations have appearances and print", not bad_annots,
                       _short(bad_annots, 4) if bad_annots else "All annotations conform"))

    lzw = []
    for x in range(1, doc.xref_length()):
        try:
            if doc.xref_is_stream(x) and "LZW" in doc.xref_get_key(x, "Filter")[1]:
                lzw.append(str(x))
        except Exception:
            continue
    out.append(Finding("8. No LZW compression", not lzw,
                       "LZW streams: " + _short(lzw) if lzw else "No LZW-compressed streams"))

    has_tid = doc.xref_get_key(-1, "ID")[0] != "null"
    out.append(Finding("9. File identifier", has_tid, "Trailer has /ID" if has_tid else "Trailer has no /ID"))
    return out
