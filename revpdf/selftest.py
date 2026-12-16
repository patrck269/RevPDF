"""End-to-end self test: `RevPDF --selftest report.json`.

Runs every major engine path (sessions, annotations, text editing, form JavaScript, OCR,
redaction, encryption, certificate signing, PDF/A, export, Office conversion) and shows the
main window, then writes {"ok": bool, "steps": [...]} and a window screenshot next to the report.
Exit code 0 when every step passed (skipped steps count as passed).
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path


class Skip(Exception):
    pass


def _sample(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    for i in range(3):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 72), f"Page {i} alpha beta gamma", fontsize=14)
    doc.set_toc([[1, "First", 1], [1, "Last", 3]])
    doc.save(path)
    doc.close()


def run(report_path: str) -> int:
    import os

    work = Path(tempfile.mkdtemp(prefix="revpdf-selftest-"))
    # keep the user's settings, sessions and signatures untouched
    os.environ["LOCALAPPDATA"] = str(work / "localappdata")
    os.environ["REVPDF_SETTINGS_INI"] = str(work / "settings.ini")

    import pymupdf
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from revpdf import paths
    from revpdf.core.session import ChangeSet, DocumentSession

    report = Path(report_path).resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([sys.argv[0]])
    steps: list[dict] = []

    def step(name: str, fn) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn()
            rec = {"name": name, "ok": True, "detail": detail or ""}
        except Skip as e:
            rec = {"name": name, "ok": True, "skipped": True, "detail": f"skipped: {e}"}
        except Exception as e:  # report every failure, keep going
            rec = {"name": name, "ok": False, "detail": f"{type(e).__name__}: {e}",
                   "trace": traceback.format_exc(limit=6)}
        rec["seconds"] = round(time.perf_counter() - t0, 2)
        steps.append(rec)

    src = work / "selftest.pdf"
    ctx: dict = {}

    def build():
        _sample(src)
        return f"{src.name}, 3 pages"

    def open_session():
        ctx["s"] = DocumentSession.open(str(src), lambda: None)
        return f"session at {ctx['s'].session_dir}"

    def annotate():
        from revpdf.core.ops import annots

        s = ctx["s"]
        quads = [r.quad for r in s.doc[0].search_for("alpha")]
        s.execute("Highlight", lambda d: annots.add_markup(d, 0, "highlight", quads, annots.Style(stroke=(1, 1, 0)),
                                                           "selftest"))
        s.execute("Text Box", lambda d: annots.add_freetext(d, 0, pymupdf.Rect(300, 300, 500, 340), "Self test box",
                                                            annots.Style(stroke=(0, 0, 0)), "selftest"))
        kinds = sorted(a.type[1] for a in s.doc[0].annots())
        assert kinds == ["FreeText", "Highlight"], kinds
        return ", ".join(kinds)

    def rotate():
        from revpdf.core.ops import pages

        s = ctx["s"]
        s.execute("Rotate", lambda d: pages.rotate(d, [2], 90))
        assert s.doc[2].rotation == 90
        s.undo()
        assert s.doc[2].rotation == 0
        s.redo()
        assert s.doc[2].rotation == 90
        return "rotate + undo/redo"

    def edit_text():
        from revpdf.core.ops import text

        s = ctx["s"]
        block = next(b for b in text.read_blocks(s.doc[1], 1) if "beta" in b.text)
        for para in block.paras:
            for run in para.runs:
                run.text = run.text.replace("beta", "DELTA")
        old = pymupdf.Rect(block.rect)
        s.execute("Edit Text", lambda d: text.replace_block(d, old, block))
        t = s.doc[1].get_text()
        assert "DELTA" in t and "beta" not in t, t
        return "beta -> DELTA"

    def forms():
        from revpdf.core.ops import formjs
        from revpdf.core.ops.forms import FieldSpec, add_field, find_field

        s = ctx["s"]
        for i, name in enumerate(("a", "b")):
            spec = FieldSpec("text", name, pymupdf.Rect(72, 400 + 30 * i, 200, 420 + 30 * i), value=str(i + 1))
            s.execute("Add Field", lambda d, spec=spec: add_field(d, 0, spec))
        total = FieldSpec("text", "total", pymupdf.Rect(72, 470, 200, 490), value="3",
                          scripts={"calc": 'AFSimple_Calculate("SUM", new Array("a","b"));'})
        s.execute("Add Field", lambda d: add_field(d, 0, total))
        xa = find_field(s.doc, 0, "a")
        s.execute("Fill", lambda d: formjs.set_value(d, 0, xa, "40"))
        fresh = pymupdf.open(s.work)
        val = next(w.field_value for w in fresh[0].widgets() if w.field_name == "total")
        fresh.close()
        assert val == "42", val
        return "total = 42"

    def ocr():
        from revpdf.core.ops import ocr as ocr_ops

        page_src = pymupdf.open()
        p = page_src.new_page()
        p.insert_text((72, 144), "INVOICE 12345", fontsize=36)
        pix = p.get_pixmap(dpi=200)
        page_src.close()
        scan = pymupdf.open()
        sp = scan.new_page()
        sp.insert_image(sp.rect, pixmap=pix)
        scan_path = work / "scan.pdf"
        scan.save(scan_path)
        scan.close()
        s2 = DocumentSession.open(str(scan_path), lambda: None)
        try:
            s2.execute("OCR", lambda d: ocr_ops.ocr_pages(d, [0], "eng", str(paths.tessdata_dir()), False, None))
            hits = s2.doc[0].search_for("INVOICE")
            assert hits, s2.doc[0].get_text()
        finally:
            s2.close()
        return f"{len(hits)} hit(s) for INVOICE"

    def redaction():
        from revpdf.core.ops import redact

        s = ctx["s"]
        rects = s.doc[2].search_for("gamma")
        s.execute("Mark", lambda d: redact.mark(d, 2, rects))
        s.execute("Apply", lambda d: redact.apply(d))
        s.needs_rewrite = True
        out = work / "redacted.pdf"
        s.save(str(out))
        data = out.read_bytes()
        assert data.count(b"%%EOF") == 1
        d = pymupdf.open(out)
        assert "gamma" not in d[2].get_text()
        d.close()
        return "gamma removed, single revision"

    def encryption():
        from revpdf.core.ops import security

        s = ctx["s"]
        s.set_security(security.encrypt_settings("user-pw", "owner-pw", pymupdf.PDF_PERM_PRINT))
        out = work / "encrypted.pdf"
        s.save(str(out))
        d = pymupdf.open(out)
        assert d.needs_pass and d.authenticate("user-pw") == 2
        d.close()
        s2 = DocumentSession.open(str(out), lambda: "owner-pw")
        try:
            assert s2.auth_level == 4 and s2.doc.page_count == 3
        finally:
            s2.close()
        return "AES-256 save + reopen"

    def signing():
        from revpdf.core.ops import sign

        pfx = work / "selftest.pfx"
        sign.create_self_signed(str(pfx), b"selftest", common_name="RevPDF Self Test")
        s3 = DocumentSession.open(str(src), lambda: None)
        try:
            signer = sign.make_signer(sign.Identity("pfx", str(pfx), b"selftest", None, "RevPDF Self Test"))
            s3.execute_external("Sign", lambda i, o: sign.sign_file(
                i, o, signer=signer, field_name="Signature1", pno=0, rect_pdf=pymupdf.Rect(72, 600, 272, 660),
                reason="Self test", location="", image_png=None, tsa_url="", certify=False),
                ChangeSet(pages=frozenset({0}), fields=True))
            res = sign.validate_file(s3.work)
            assert res and res[0].intact and res[0].valid, res
        finally:
            s3.close()
        return res[0].summary

    def pdfa():
        from revpdf.core.ops import pdfa as pdfa_ops

        out = work / "pdfa.pdf"
        pdfa_ops.convert(str(src), str(out), title="Self test")
        d = pymupdf.open(out)
        findings = pdfa_ops.check(d)
        d.close()
        bad = [f.rule for f in findings if not f.ok]
        assert not bad, bad
        return f"{len(findings)} rules ok"

    def export():
        from revpdf.core.ops import export as ex

        d = pymupdf.open(src)
        try:
            pngs = ex.to_images(d, [0], str(work / "png"), "selftest", "png", 72, None)
            ex.to_html(d, [0, 1], str(work / "selftest.html"))
            data = d.tobytes()
        finally:
            d.close()
        ex.to_docx(data, str(work / "selftest.docx"), None, None)
        import docx

        text = "\n".join(p.text for p in docx.Document(str(work / "selftest.docx")).paragraphs)
        assert pngs and "alpha" in (work / "selftest.html").read_text(encoding="utf-8") and "alpha" in text
        return "PNG, HTML, DOCX"

    def office():
        from revpdf.core.ops import create

        if not create.office_available().get("Word"):
            raise Skip("Microsoft Word is not registered")
        import docx

        doc = docx.Document()
        doc.add_paragraph("hello office")
        p = work / "office.docx"
        doc.save(p)
        out = work / "office.pdf"
        create.office_to_pdf(str(p), str(out))
        d = pymupdf.open(out)
        t = d[0].get_text()
        d.close()
        assert "hello office" in t, t
        return "Word -> PDF"

    def window():
        from revpdf.ui.main_window import MainWindow

        win = MainWindow()
        win.resize(1280, 860)
        win.show()
        tab = win.open_path(str(src))
        assert tab is not None
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.02)
        tab.view.drain_render_queue()
        win.thumbnails_panel.model.drain() if win.thumbnails_panel.model else None
        for _ in range(5):
            app.processEvents()
        tab.view.drain_render_queue()
        app.processEvents()
        shot = report.parent / "selftest.png"
        win.grab().save(str(shot))
        win.ask_save = lambda t: None  # never prompt
        for t in list(win.tabs_list()):
            t.close_session()
        win.tabs.clear()
        win.close()
        win.deleteLater()
        return str(shot)

    for name, fn in (("build document", build), ("open session", open_session), ("annotations", annotate),
                     ("rotate pages", rotate), ("edit text", edit_text), ("form JavaScript", forms),
                     ("OCR", ocr), ("redaction", redaction), ("AES-256 encryption", encryption),
                     ("certificate signing", signing), ("PDF/A", pdfa), ("export", export),
                     ("Office conversion", office), ("main window", window)):
        step(name, fn)
    if "s" in ctx:
        ctx["s"].close()
    QTimer.singleShot(0, app.quit)
    app.exec()
    ok = all(s["ok"] for s in steps)
    report.write_text(json.dumps({"ok": ok, "steps": steps}, indent=2), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1
