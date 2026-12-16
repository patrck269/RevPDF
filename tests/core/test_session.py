import hashlib
import os
from pathlib import Path

import pymupdf
import pytest

from revpdf.core.session import ChangeSet, CommandError, DocumentSession, SecuritySettings


def fingerprint(doc):
    pages = []
    for page in doc:
        pages.append((
            page.get_text(),
            page.rotation,
            tuple(round(v, 2) for v in page.cropbox),
            sorted(a.type[1] for a in page.annots()),
            sorted((w.field_name, w.field_type) for w in page.widgets()),
            len(page.get_links()),
            hashlib.md5(page.get_pixmap(dpi=24, alpha=False).samples).hexdigest(),
        ))
    return (doc.page_count, doc.get_toc(), doc.metadata.get("title"), tuple(pages))


def _png():
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.clear_with(80)
    return pix.tobytes("png")


def _chain(other_pdf):
    def annot(d):
        d[0].add_rect_annot(pymupdf.Rect(300, 300, 400, 400)).update()
        return ChangeSet(pages=frozenset({0}), annots=True)

    def freetext(d):
        d[0].add_freetext_annot(pymupdf.Rect(300, 450, 500, 500), "free text").update()
        return ChangeSet(pages=frozenset({0}), annots=True)

    def new_page(d):
        d.new_page(width=300, height=300).insert_text((20, 40), "NEW PAGE")
        return ChangeSet()

    def insert_pdf(d):
        src = pymupdf.open(other_pdf)
        d.insert_pdf(src, from_page=0, to_page=0)
        src.close()
        return ChangeSet()

    def rotate(d):
        d[1].set_rotation(90)
        return ChangeSet(pages=frozenset({1}))

    def delete(d):
        d.delete_page(2)
        return ChangeSet()

    def move(d):
        d.move_page(0, -1)
        return ChangeSet()

    def select(d):
        d.select(list(reversed(range(d.page_count))))
        return ChangeSet()

    def crop(d):
        d[0].set_cropbox(pymupdf.Rect(10, 10, 280, 280))
        return ChangeSet(pages=frozenset({0}))

    def image(d):
        d[1].insert_image(pymupdf.Rect(50, 500, 150, 600), stream=_png())
        return ChangeSet(pages=frozenset({1}))

    def redact(d):
        p = d[2]
        for r in p.search_for("alpha"):
            p.add_redact_annot(r)
        p.apply_redactions()
        return ChangeSet(pages=frozenset({2}))

    def set_toc(d):
        d.set_toc([[1, "First", 1], [2, "Second", 2]])
        return ChangeSet(pages=frozenset(), toc=True)

    def link(d):
        d[1].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 600, 200, 620), "uri": "https://x.y"})
        return ChangeSet(pages=frozenset({1}))

    def widget(d):
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.field_name = "f1"
        w.rect = pymupdf.Rect(72, 650, 250, 670)
        w.field_value = "hello"
        d[1].add_widget(w)
        return ChangeSet(pages=frozenset({1}), fields=True)

    def sig_widget(d):
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_SIGNATURE
        w.field_name = "sig1"
        w.rect = pymupdf.Rect(72, 680, 250, 720)
        d[1].add_widget(w)
        return ChangeSet(pages=frozenset({1}), fields=True)

    def metadata(d):
        m = d.metadata
        m["title"] = "Chain title"
        d.set_metadata(m)
        return ChangeSet(pages=frozenset())

    def htmlbox(d):
        d[2].insert_htmlbox(pymupdf.Rect(72, 300, 400, 400), "<b>HTML box</b> text")
        return ChangeSet(pages=frozenset({2}))

    def subset(d):
        d.subset_fonts()
        return ChangeSet()

    def delete_annot(d):
        for p in d:
            for a in p.annots():
                if a.type[0] == pymupdf.PDF_ANNOT_SQUARE:
                    p.delete_annot(a)
                    return ChangeSet(annots=True)
        raise AssertionError("no square annot")

    def multi(d):
        d[0].insert_text((30, 30), "MULTI")
        d[-1].set_rotation(180)
        d.new_page(-1)
        return ChangeSet()

    return [annot, freetext, new_page, insert_pdf, rotate, delete, move, select, crop, image, redact,
            set_toc, link, widget, sig_widget, metadata, htmlbox, subset, delete_annot, multi]


def test_twenty_command_chain_undo_redo(sample_pdf, tmp_path):
    other = tmp_path / "other.pdf"
    o = pymupdf.open()
    o.new_page().insert_text((72, 72), "OTHER DOC")
    o.save(other)
    o.close()

    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        states = [fingerprint(s.doc)]
        prev_bytes = Path(s.work).read_bytes()
        for fn in _chain(str(other)):
            captured = {}

            def wrapped(d, fn=fn):
                cs = fn(d)
                captured["fp"] = fingerprint(d)
                return cs

            s.execute(fn.__name__, wrapped)
            cur = Path(s.work).read_bytes()
            assert cur.startswith(prev_bytes), fn.__name__
            assert len(cur) > len(prev_bytes), fn.__name__
            fresh = pymupdf.open(s.work)
            assert fingerprint(fresh) == captured["fp"], fn.__name__
            fresh.close()
            prev_bytes = cur
            states.append(fingerprint(s.doc))
        assert s.pos == 20
        for i in range(20, 0, -1):
            s.undo()
            assert fingerprint(s.doc) == states[i - 1], i
        assert not s.can_undo
        for i in range(1, 11):
            s.redo()
            assert fingerprint(s.doc) == states[i], i
        assert s.can_redo
        s.execute("late", lambda d: (d[0].insert_text((40, 200), "LATE"), ChangeSet())[1])
        assert not s.can_redo
        assert "LATE" in s.doc[0].get_text()
        fresh = pymupdf.open(s.work)
        assert "LATE" in fresh[0].get_text()
        fresh.close()
    finally:
        s.close()


def test_exception_leaves_file_unchanged(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        size = os.path.getsize(s.work)

        def bad(d):
            d[0].insert_text((10, 10), "x")
            raise ValueError("boom")

        with pytest.raises(CommandError, match="boom"):
            s.execute("bad", bad)
        assert os.path.getsize(s.work) == size
        assert not s.can_undo
        assert "x" not in s.doc[0].get_text().split()
    finally:
        s.close()


def test_preserve_save_with_signatures_is_byte_identical(sample_pdf, tmp_path):
    d = pymupdf.open(sample_pdf)
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_SIGNATURE
    w.field_name = "sig"
    w.rect = pymupdf.Rect(72, 600, 250, 650)
    d[0].add_widget(w)
    d.xref_set_key(d.pdf_catalog(), "AcroForm/SigFlags", "3")
    signed = tmp_path / "signed.pdf"
    d.save(signed)
    d.close()
    s = DocumentSession.open(str(signed), lambda: None)
    try:
        assert s.has_signatures
        s.execute("note", lambda d: (d[0].add_text_annot((300, 300), "hi"), ChangeSet(annots=True))[1])
        out = tmp_path / "out.pdf"
        s.save(str(out))
        assert out.read_bytes() == Path(s.work).read_bytes()
        assert not s.is_dirty
    finally:
        s.close()


def test_rewrite_save_resets_history(sample_pdf, tmp_path):
    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        def red(d):
            p = d[0]
            for r in p.search_for("beta"):
                p.add_redact_annot(r)
            p.apply_redactions()
            return ChangeSet(pages=frozenset({0}))

        s.execute("redact", red)
        s.needs_rewrite = True
        out = tmp_path / "red.pdf"
        s.save(str(out))
        data = out.read_bytes()
        assert data.count(b"%%EOF") == 1
        assert not list(Path(s.session_dir).glob("rev_*.bin"))
        assert Path(s.work).read_bytes() == data
        assert not s.can_undo
        assert not s.is_dirty
    finally:
        s.close()


def test_encrypted_permissions_unlock_and_keep(encrypted_pdf, tmp_path):
    s = DocumentSession.open(encrypted_pdf, lambda: "u")
    try:
        assert s.auth_level == 2
        assert not s.can(pymupdf.PDF_PERM_MODIFY)
        assert s.can(pymupdf.PDF_PERM_PRINT)
        assert not s.unlock("wrong")
        assert s.unlock("o")
        assert s.can(pymupdf.PDF_PERM_MODIFY)
        s.execute("t", lambda d: (d[0].insert_text((72, 300), "ADDED"), ChangeSet(pages=frozenset({0})))[1])
        out = tmp_path / "enc_out.pdf"
        s.save(str(out))
        d = pymupdf.open(str(out))
        assert d.needs_pass
        assert d.authenticate("u") == 2
        assert "ADDED" in d[0].get_text()
        d.close()
    finally:
        s.close()


def test_wrong_password_raises(encrypted_pdf):
    with pytest.raises(CommandError, match="Incorrect password"):
        DocumentSession.open(encrypted_pdf, lambda: "nope")


def test_security_settings_applied_on_save(sample_pdf, tmp_path):
    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        s.set_security(SecuritySettings(pymupdf.PDF_ENCRYPT_AES_256, "uu", "oo", pymupdf.PDF_PERM_PRINT))
        assert s.is_dirty
        out = tmp_path / "sec.pdf"
        s.save(str(out))
        assert not s.is_dirty
        d = pymupdf.open(str(out))
        assert d.needs_pass and d.authenticate("uu") == 2
        d.close()
        s.execute("t", lambda d: (d[0].insert_text((72, 300), "X"), ChangeSet())[1])
        s.save()
    finally:
        s.close()


def test_recover_session(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    s.execute("t", lambda d: (d[0].insert_text((72, 300), "RECOVER ME"), ChangeSet())[1])
    s.execute("t2", lambda d: (d[0].insert_text((72, 400), "SECOND"), ChangeSet())[1])
    s.undo()
    d = s.session_dir
    s._close_doc()
    s._release_lock()
    r = DocumentSession.recover(str(d))
    try:
        assert r.pos == 1 and r.can_redo and r.is_dirty
        assert "RECOVER ME" in r.doc[0].get_text()
        r.redo()
        assert "SECOND" in r.doc[0].get_text()
    finally:
        r.close()


def test_from_image_file(tmp_path):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 30), False)
    pix.clear_with(200)
    p = tmp_path / "img.png"
    pix.save(p)
    s = DocumentSession.open(str(p), lambda: None)
    try:
        assert s.source_path is None and s.title == "img.pdf"
        assert s.doc.page_count == 1 and s.is_dirty
    finally:
        s.close()
