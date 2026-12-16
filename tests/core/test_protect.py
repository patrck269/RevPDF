import os
import subprocess
from pathlib import Path

import pymupdf
import pytest

from revpdf.core.ops import redact, security, sign
from revpdf.core.session import ChangeSet, DocumentSession


@pytest.fixture
def session(sample_pdf):
    s = DocumentSession.open(sample_pdf, lambda: None)
    yield s
    s.close()


def _mark_beta(s):
    rects = s.doc[0].search_for("beta")
    s.execute("Mark", lambda d: redact.mark(d, 0, rects))


def test_redaction_apply_and_rewrite_save(session, tmp_path):
    _mark_beta(session)
    session.execute("Apply", lambda d: redact.apply(d))
    session.needs_rewrite = True
    assert "beta" not in session.doc[0].get_text()
    out = tmp_path / "red.pdf"
    session.save(str(out))
    data = out.read_bytes()
    assert data.count(b"%%EOF") == 1
    assert not list(Path(session.session_dir).glob("rev_*.bin"))
    d = pymupdf.open(out)
    assert "beta" not in d[0].get_text()
    assert "beta" in d[1].get_text() and "beta" in d[2].get_text()


def test_redaction_undo_before_save(session):
    _mark_beta(session)
    session.execute("Apply", lambda d: redact.apply(d))
    session.undo()
    assert "beta" in session.doc[0].get_text()
    assert redact.pages_with_marks(session.doc) == [0]
    session.redo()
    assert "beta" not in session.doc[0].get_text()
    session.execute("Note", lambda d: (d[1].add_text_annot((300, 300), "after"), ChangeSet(annots=True))[1])
    session.undo()
    session.undo()
    assert "beta" in session.doc[0].get_text()
    session.undo()
    assert not session.can_undo and not redact.pages_with_marks(session.doc)
    for _ in range(3):
        session.redo()
    assert "beta" not in session.doc[0].get_text() and len(list(session.doc[1].annots())) == 1


def test_find_redact_ssn(tmp_path):
    p = tmp_path / "ssn.pdf"
    d = pymupdf.open()
    d.new_page().insert_text((72, 100), "SSN 123-45-6789 and phone 555-123-4567", fontsize=12)
    d.save(p)
    d.close()
    s = DocumentSession.open(str(p), lambda: None)
    try:
        hits = redact.find_matches(s.doc, [redact.PRESETS["Social Security numbers"]], True)
        assert [h[2] for h in hits] == ["123-45-6789"]
        s.execute("Mark", lambda d: redact.mark_many(d, [(pno, r) for pno, r, _ in hits]))
        s.execute("Apply", lambda d: redact.apply(d))
        assert "123-45-6789" not in s.doc[0].get_text()
        assert "555-123-4567" in s.doc[0].get_text()
    finally:
        s.close()


def test_sanitize_clears_metadata(sample_pdf):
    d = pymupdf.open(sample_pdf)
    d.set_metadata({"author": "Secret Author", "title": "T"})
    d.saveIncr()
    d.close()
    s = DocumentSession.open(sample_pdf, lambda: None)
    try:
        s.execute("Sanitize", lambda d: redact.sanitize(d))
        assert not s.doc.metadata.get("author")
    finally:
        s.close()


def test_security_encrypt_and_remove(session, tmp_path):
    perms = pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY
    session.set_security(security.encrypt_settings("u", "o", perms))
    out = tmp_path / "enc.pdf"
    session.save(str(out))
    d = pymupdf.open(out)
    assert d.needs_pass and d.authenticate("u") == 2
    assert d.permissions & pymupdf.PDF_PERM_COPY and not d.permissions & pymupdf.PDF_PERM_MODIFY
    d.close()
    session.set_security(security.remove_settings())
    out2 = tmp_path / "plain.pdf"
    session.save(str(out2))
    d = pymupdf.open(out2)
    assert not d.needs_pass and not d.metadata.get("encryption")
    d.close()


@pytest.fixture(scope="module")
def pfx(tmp_path_factory):
    p = tmp_path_factory.mktemp("id") / "me.pfx"
    sign.create_self_signed(str(p), b"secret", common_name="Test Signer", email="t@example.com", org="RevPDF")
    return str(p)


def _sign(session, pfx_path, field="Signature1"):
    ident = sign.Identity("pfx", pfx_path, b"secret", None, "Test Signer")
    signer = sign.make_signer(ident)
    session.execute_external("Sign", lambda i, o: sign.sign_file(
        i, o, signer=signer, field_name=field, pno=0, rect_pdf=pymupdf.Rect(72, 600, 272, 660), reason="Approve",
        location="Here", image_png=None, tsa_url="", certify=False, password=session.password),
        ChangeSet(pages=frozenset({0}), fields=True))
    session.has_signatures = True


def test_sign_validate_and_later_annotation(session, pfx, tmp_path):
    _sign(session, pfx)
    st = sign.validate_file(session.work)
    assert len(st) == 1 and st[0].intact and st[0].valid and not st[0].trusted
    assert st[0].covers_whole_file and st[0].signer.startswith("Common Name: Test Signer") or "Test Signer" in st[0].signer
    session.execute("Note", lambda d: (d[0].add_text_annot((300, 300), "later"), ChangeSet(annots=True))[1])
    out = tmp_path / "signed.pdf"
    session.save(str(out))
    st = sign.validate_file(str(out))
    assert st[0].intact and st[0].valid and st[0].modified_after
    assert st[0].level == "orange"
    # undo/redo round trip keeps the signature
    session.undo()
    session.undo()
    session.redo()
    st = sign.validate_file(session.work)
    assert st[0].intact and st[0].valid and not st[0].modified_after


def test_sign_encrypted(encrypted_pdf, pfx):
    s = DocumentSession.open(encrypted_pdf, lambda: "o")
    try:
        _sign(s, pfx)
        st = sign.validate_file(s.work, "o")
        assert st[0].intact and st[0].valid
    finally:
        s.close()


def _import_pfx(pfx_path: str) -> str | None:
    cmd = (f"$p = ConvertTo-SecureString 'secret' -AsPlainText -Force; "
           f"(Import-PfxCertificate -FilePath '{pfx_path}' -CertStoreLocation Cert:\\CurrentUser\\My -Password $p).Thumbprint")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=60)
    tp = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    return tp or None


def _remove_cert(tp: str) -> None:
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"Remove-Item Cert:\\CurrentUser\\My\\{tp}"],
                   capture_output=True, timeout=60)


def test_windows_store_signer(session, pfx):
    if os.environ.get("REVPDF_SKIP_STORE_TEST"):
        pytest.skip("store test disabled")
    tp = _import_pfx(pfx)
    if not tp:
        pytest.skip("cannot import a certificate into CurrentUser\\My")
    try:
        ids = [i for i in sign.list_store_identities() if i.thumbprint == tp]
        assert ids, "imported certificate not listed"
        signer = sign.make_signer(ids[0])
        session.execute_external("Sign", lambda i, o: sign.sign_file(
            i, o, signer=signer, field_name="StoreSig", pno=0, rect_pdf=pymupdf.Rect(72, 500, 272, 560), reason="",
            location="", image_png=None, tsa_url="", certify=False), ChangeSet(fields=True))
        st = sign.validate_file(session.work)
        assert st[0].intact and st[0].valid
    finally:
        _remove_cert(tp)
