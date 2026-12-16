"""Certificate signatures (pyHanko): PFX and Windows certificate store identities,
validation against the Windows root store, self-signed ID creation."""
from __future__ import annotations

import ctypes
import datetime as dt
import hashlib
import io
import logging
import ssl
from ctypes import wintypes
from dataclasses import dataclass
from typing import Literal

import pymupdf

from revpdf.core.session import CommandError


@dataclass
class Identity:
    kind: Literal["pfx", "store"]
    pfx_path: str | None
    passphrase: bytes | None
    thumbprint: str | None
    subject: str
    exportable: bool = True


@dataclass
class SigStatus:
    field: str
    signer: str
    signing_time: dt.datetime | None
    intact: bool
    valid: bool
    trusted: bool
    covers_whole_file: bool
    modified_after: bool
    summary: str

    @property
    def level(self) -> str:
        """green | yellow | orange | red (signatures panel colour)."""
        if not (self.intact and self.valid):
            return "red"
        if self.modified_after:
            return "orange"
        return "green" if self.trusted else "yellow"


# --------------------------------------------------------------------------- Windows store (CryptoAPI / CNG)
class CERT_CONTEXT(ctypes.Structure):
    _fields_ = [("dwCertEncodingType", wintypes.DWORD), ("pbCertEncoded", ctypes.POINTER(ctypes.c_ubyte)),
                ("cbCertEncoded", wintypes.DWORD), ("pCertInfo", ctypes.c_void_p), ("hCertStore", ctypes.c_void_p)]


PCCERT_CONTEXT = ctypes.POINTER(CERT_CONTEXT)


class BCRYPT_PKCS1_PADDING_INFO(ctypes.Structure):
    _fields_ = [("pszAlgId", wintypes.LPCWSTR)]


CERT_KEY_PROV_INFO_PROP_ID = 2
CRYPT_ACQUIRE_ONLY_NCRYPT_KEY_FLAG = 0x00040000
CRYPT_ACQUIRE_CACHE_FLAG = 0x00000001
BCRYPT_PAD_PKCS1 = 0x00000002
NCRYPT_EXPORT_POLICY_PROPERTY = "Export Policy"
NCRYPT_ALLOW_EXPORT_FLAG = 0x1
NCRYPT_ALLOW_PLAINTEXT_EXPORT_FLAG = 0x2

_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_ncrypt = ctypes.WinDLL("ncrypt", use_last_error=True)
_crypt32.CertOpenSystemStoreW.restype = ctypes.c_void_p
_crypt32.CertOpenSystemStoreW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
_crypt32.CertEnumCertificatesInStore.restype = PCCERT_CONTEXT
_crypt32.CertEnumCertificatesInStore.argtypes = [ctypes.c_void_p, PCCERT_CONTEXT]
_crypt32.CertDuplicateCertificateContext.restype = PCCERT_CONTEXT
_crypt32.CertDuplicateCertificateContext.argtypes = [PCCERT_CONTEXT]
_crypt32.CertFreeCertificateContext.argtypes = [PCCERT_CONTEXT]
_crypt32.CertCloseStore.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_crypt32.CertGetCertificateContextProperty.restype = wintypes.BOOL
_crypt32.CertGetCertificateContextProperty.argtypes = [PCCERT_CONTEXT, wintypes.DWORD, ctypes.c_void_p,
                                                       ctypes.POINTER(wintypes.DWORD)]
_crypt32.CryptAcquireCertificatePrivateKey.restype = wintypes.BOOL
_crypt32.CryptAcquireCertificatePrivateKey.argtypes = [PCCERT_CONTEXT, wintypes.DWORD, ctypes.c_void_p,
                                                       ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(wintypes.DWORD),
                                                       ctypes.POINTER(wintypes.BOOL)]
_ncrypt.NCryptSignHash.restype = ctypes.c_long
_ncrypt.NCryptSignHash.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
_ncrypt.NCryptFreeObject.argtypes = [ctypes.c_size_t]
_ncrypt.NCryptGetProperty.restype = ctypes.c_long
_ncrypt.NCryptGetProperty.argtypes = [ctypes.c_size_t, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]


def _der(ctx) -> bytes:
    c = ctx.contents
    return ctypes.string_at(c.pbCertEncoded, c.cbCertEncoded)


def _store_certs(name: str) -> list[bytes]:
    store = _crypt32.CertOpenSystemStoreW(None, name)
    if not store:
        return []
    out = []
    try:
        ctx = _crypt32.CertEnumCertificatesInStore(store, None)
        while ctx:
            out.append(_der(ctx))
            ctx = _crypt32.CertEnumCertificatesInStore(store, ctx)
    finally:
        _crypt32.CertCloseStore(store, 0)
    return out


def _has_private_key(ctx) -> bool:
    size = wintypes.DWORD(0)
    return bool(_crypt32.CertGetCertificateContextProperty(ctx, CERT_KEY_PROV_INFO_PROP_ID, None, ctypes.byref(size)))


class _StoreKey:
    """Certificate context + CNG key handle for one MY-store certificate."""

    def __init__(self, thumbprint: str, silent: bool = False):
        self.store = _crypt32.CertOpenSystemStoreW(None, "MY")
        if not self.store:
            raise CommandError("Cannot open the Windows certificate store")
        self.ctx = None
        ctx = _crypt32.CertEnumCertificatesInStore(self.store, None)
        while ctx:
            if hashlib.sha1(_der(ctx)).hexdigest().upper() == thumbprint.upper():
                self.ctx = _crypt32.CertDuplicateCertificateContext(ctx)
                _crypt32.CertFreeCertificateContext(ctx)
                break
            ctx = _crypt32.CertEnumCertificatesInStore(self.store, ctx)
        if not self.ctx:
            self.close()
            raise CommandError("The certificate is no longer in the Windows certificate store")
        self.der = _der(self.ctx)
        key = ctypes.c_size_t(0)
        spec = wintypes.DWORD(0)
        free = wintypes.BOOL(False)
        flags = CRYPT_ACQUIRE_ONLY_NCRYPT_KEY_FLAG | (0x40 if silent else 0)  # 0x40 = CRYPT_ACQUIRE_SILENT_FLAG
        if not _crypt32.CryptAcquireCertificatePrivateKey(self.ctx, flags, None, ctypes.byref(key), ctypes.byref(spec),
                                                          ctypes.byref(free)):
            err = ctypes.get_last_error()
            self.close()
            raise CommandError(f"Cannot access the private key of this certificate (error 0x{err & 0xFFFFFFFF:08X})")
        self.key = key.value
        self.free_key = bool(free.value)

    def exportable(self) -> bool:
        val = wintypes.DWORD(0)
        size = wintypes.DWORD(0)
        st = _ncrypt.NCryptGetProperty(self.key, NCRYPT_EXPORT_POLICY_PROPERTY, ctypes.byref(val), 4,
                                       ctypes.byref(size), 0)
        return st == 0 and bool(val.value & (NCRYPT_ALLOW_EXPORT_FLAG | NCRYPT_ALLOW_PLAINTEXT_EXPORT_FLAG))

    def sign_hash(self, digest: bytes, alg: str, rsa: bool) -> bytes:
        hbuf = ctypes.create_string_buffer(digest, len(digest))
        pad = BCRYPT_PKCS1_PADDING_INFO(alg.upper()) if rsa else None
        ppad = ctypes.byref(pad) if pad is not None else None
        flags = BCRYPT_PAD_PKCS1 if rsa else 0
        size = wintypes.DWORD(0)
        st = _ncrypt.NCryptSignHash(self.key, ppad, hbuf, len(digest), None, 0, ctypes.byref(size), flags)
        if st != 0:
            raise CommandError(f"Windows refused to sign (NCryptSignHash 0x{st & 0xFFFFFFFF:08X})")
        out = ctypes.create_string_buffer(size.value)
        st = _ncrypt.NCryptSignHash(self.key, ppad, hbuf, len(digest), out, size, ctypes.byref(size), flags)
        if st != 0:
            raise CommandError(f"Windows refused to sign (NCryptSignHash 0x{st & 0xFFFFFFFF:08X})")
        return out.raw[: size.value]

    def close(self) -> None:
        if getattr(self, "key", None) and self.free_key:
            _ncrypt.NCryptFreeObject(self.key)
            self.key = 0
        if self.ctx:
            _crypt32.CertFreeCertificateContext(self.ctx)
            self.ctx = None
        if self.store:
            _crypt32.CertCloseStore(self.store, 0)
            self.store = None


def _subject(cert) -> str:
    try:
        return cert.subject.human_friendly
    except Exception:
        return "Unknown"


def list_store_identities() -> list[Identity]:
    """CurrentUser\\MY certificates that have a private key."""
    from asn1crypto import x509

    out = []
    store = _crypt32.CertOpenSystemStoreW(None, "MY")
    if not store:
        return out
    try:
        ctx = _crypt32.CertEnumCertificatesInStore(store, None)
        while ctx:
            if _has_private_key(ctx):
                der = _der(ctx)
                cert = x509.Certificate.load(der)
                now = dt.datetime.now(dt.timezone.utc)
                nb, na = cert["tbs_certificate"]["validity"]["not_before"].native, cert["tbs_certificate"]["validity"]["not_after"].native
                if nb <= now <= na:
                    tp = hashlib.sha1(der).hexdigest().upper()
                    exportable = True
                    try:
                        k = _StoreKey(tp, silent=True)
                        exportable = k.exportable()
                        k.close()
                    except CommandError:
                        exportable = False
                    out.append(Identity("store", None, None, tp, _subject(cert), exportable))
            ctx = _crypt32.CertEnumCertificatesInStore(store, ctx)
    finally:
        _crypt32.CertCloseStore(store, 0)
    return out


def _chain(cert_der: bytes) -> list:
    """Issuer chain (excluding the leaf) assembled from the CurrentUser CA/ROOT/MY stores."""
    from asn1crypto import x509

    pool = {}
    for name in ("CA", "ROOT", "MY"):
        for der in _store_certs(name):
            try:
                c = x509.Certificate.load(der)
                pool.setdefault(c.subject.dump(), c)
            except Exception:
                continue
    out = []
    cur = x509.Certificate.load(cert_der)
    seen = {cur.sha256}
    while cur.issuer.dump() != cur.subject.dump():
        issuer = pool.get(cur.issuer.dump())
        if issuer is None or issuer.sha256 in seen:
            break
        out.append(issuer)
        seen.add(issuer.sha256)
        cur = issuer
    return out


def _windows_store_signer_class():
    from asn1crypto import x509
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    from pyhanko.sign.signers import Signer
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    class WindowsStoreSigner(Signer):
        def __init__(self, thumbprint: str):
            key = _StoreKey(thumbprint)
            self._thumb = thumbprint
            der = key.der
            key.close()
            cert = x509.Certificate.load(der)
            self._rsa = cert.public_key.algorithm == "rsa"
            self._bits = cert.public_key.bit_size
            reg = SimpleCertificateStore.from_certs([cert] + _chain(der))
            super().__init__(signing_cert=cert, cert_registry=reg)

        async def async_sign_raw(self, data: bytes, digest_algorithm: str, dry_run: bool = False) -> bytes:
            if dry_run:
                n = (self._bits + 7) // 8
                return bytes(n if self._rsa else 2 * n + 9)
            digest = hashlib.new(digest_algorithm, data).digest()
            key = _StoreKey(self._thumb)
            try:
                sig = key.sign_hash(digest, digest_algorithm, self._rsa)
            finally:
                key.close()
            if self._rsa:
                return sig
            half = len(sig) // 2
            return encode_dss_signature(int.from_bytes(sig[:half], "big"), int.from_bytes(sig[half:], "big"))

    return WindowsStoreSigner


def make_signer(identity: Identity):
    if identity.kind == "pfx":
        from pyhanko.sign.signers import SimpleSigner

        signer = SimpleSigner.load_pkcs12(pfx_file=identity.pfx_path, passphrase=identity.passphrase)
        if signer is None:
            raise CommandError("Cannot open the digital ID file: wrong password or unsupported file")
        return signer
    return _windows_store_signer_class()(identity.thumbprint)


def pfx_subject(pfx_path: str, passphrase: bytes | None) -> str:
    from cryptography.hazmat.primitives.serialization import pkcs12

    try:
        with open(pfx_path, "rb") as f:
            key, cert, _extra = pkcs12.load_key_and_certificates(f.read(), passphrase)
    except (ValueError, OSError) as e:
        raise CommandError(f"Cannot open the digital ID file: {e}") from e
    if cert is None or key is None:
        raise CommandError("The digital ID file has no certificate with a private key")
    return cert.subject.rfc4514_string()


# --------------------------------------------------------------------------- signing
def _pdf_box(in_path: str, password: str | None, pno: int, rect_pdf: pymupdf.Rect) -> tuple[int, int, int, int]:
    doc = pymupdf.open(in_path)
    try:
        if doc.needs_pass:
            doc.authenticate(password or "")
        page = doc[pno]
        r = pymupdf.Rect(rect_pdf) * ~page.transformation_matrix
        r.normalize()
        return (round(r.x0), round(r.y0), round(r.x1), round(r.y1))
    finally:
        doc.close()


def existing_sig_fields(in_path: str, password: str | None = None) -> dict[str, bool]:
    """Signature field names -> already signed."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.fields import enumerate_sig_fields

    with open(in_path, "rb") as f:
        r = PdfFileReader(f, strict=False)
        if r.encrypted:
            r.decrypt(password or "")
        return {name: value is not None for name, value, _ref in enumerate_sig_fields(r)}


def sign_file(in_path: str, out_path: str, *, signer, field_name: str, pno: int, rect_pdf: pymupdf.Rect | None,
              reason: str, location: str, image_png: bytes | None, tsa_url: str, certify: bool,
              password: str | None = None) -> None:
    from pyhanko.pdf_utils.images import PdfImage
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import timestamps
    from pyhanko.sign.fields import SigFieldSpec, SigSeedSubFilter
    from pyhanko.sign.signers import PdfSignatureMetadata, PdfSigner
    from pyhanko.stamp import TextStampStyle

    existing = existing_sig_fields(in_path, password)
    if existing.get(field_name):
        raise CommandError(f"The signature field {field_name} is already signed")
    new_spec = None
    if field_name not in existing:
        box = _pdf_box(in_path, password, pno, rect_pdf) if rect_pdf is not None else None
        new_spec = SigFieldSpec(field_name, on_page=pno, box=box)
    with open(in_path, "rb") as inf:
        w = IncrementalPdfFileWriter(inf, strict=False)
        if w.prev.encrypted:
            w.encrypt(password or "")
            if not hasattr(w._encrypt, "idnum"):
                # MuPDF writes /Encrypt as a direct dictionary in its trailers; pyHanko's writer
                # needs an indirect object so it can exempt it from encryption.
                w._encrypt = w.add_object(w._encrypt)
        background = None
        if image_png:
            from PIL import Image

            background = PdfImage(Image.open(io.BytesIO(image_png)), writer=w)
        style = TextStampStyle(stamp_text="Digitally signed by %(signer)s\nDate: %(ts)s", background=background,
                               border_width=0)
        meta = PdfSignatureMetadata(field_name=field_name, reason=reason or None, location=location or None,
                                    md_algorithm="sha256", subfilter=SigSeedSubFilter.PADES, certify=certify)
        timestamper = timestamps.HTTPTimeStamper(tsa_url) if tsa_url else None
        pdf_signer = PdfSigner(meta, signer=signer, timestamper=timestamper, stamp_style=style, new_field_spec=new_spec)
        with open(out_path, "wb") as outf:
            pdf_signer.sign_pdf(w, output=outf)


# --------------------------------------------------------------------------- validation
def _trust_roots() -> list:
    from asn1crypto import x509

    roots = []
    for store in ("ROOT", "CA"):
        try:
            items = ssl.enum_certificates(store)
        except OSError:
            continue
        for der, enc, trust in items:
            if enc == "x509_asn" and store == "ROOT":
                try:
                    roots.append(x509.Certificate.load(der))
                except Exception:
                    pass
    return roots


def validate_file(path: str, password: str | None = None) -> list[SigStatus]:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation.errors import SignatureValidationError
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko.sign.validation.status import SignatureCoverageLevel
    from pyhanko_certvalidator import ValidationContext

    # pyHanko logs every untrusted chain with a traceback; the outcome is reported in SigStatus
    for name in ("pyhanko", "pyhanko_certvalidator"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    roots = _trust_roots()
    out: list[SigStatus] = []
    with open(path, "rb") as f:
        r = PdfFileReader(f, strict=False)
        if r.encrypted:
            r.decrypt(password or "")
        for sig in r.embedded_signatures:
            name = sig.field_name
            vc = ValidationContext(trust_roots=roots, allow_fetching=False)
            try:
                st = validate_pdf_signature(sig, vc)
            except (SignatureValidationError, ValueError) as e:
                out.append(SigStatus(name, "Unknown", None, False, False, False, False, False, f"Invalid: {e}"))
                continue
            whole = st.coverage == SignatureCoverageLevel.ENTIRE_FILE
            signer = _subject(st.signing_cert) if st.signing_cert is not None else "Unknown"
            when = st.signer_reported_dt
            s = SigStatus(name, signer, when, bool(st.intact), bool(st.valid), bool(st.trusted), whole, not whole, "")
            date = when.strftime("%Y-%m-%d %H:%M") if when else "an unknown date"
            if not (s.intact and s.valid):
                s.summary = "Invalid signature: the document or signature has been altered or corrupted"
            elif s.modified_after:
                s.summary = f"Valid signature by {signer} on {date}; the document was changed after signing"
            elif s.trusted:
                s.summary = f"Valid, signed by {signer} on {date}"
            else:
                s.summary = f"Valid signature by {signer} on {date}, but the signer's identity is not trusted"
            out.append(s)
    return out


# --------------------------------------------------------------------------- self-signed digital IDs
def create_self_signed(pfx_path: str, passphrase: bytes, *, common_name: str, email: str = "", org: str = "",
                       years: int = 5) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if not common_name.strip():
        raise CommandError("Enter a name for the digital ID")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, common_name.strip())]
    if org.strip():
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org.strip()))
    if email.strip():
        attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email.strip()))
    name = x509.Name(attrs)
    now = dt.datetime.now(dt.timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365 * years))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION,
                                              x509.ObjectIdentifier("1.2.840.113583.1.1.5")]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )
    if email.strip():
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.RFC822Name(email.strip())]), critical=False)
    cert = builder.sign(key, hashes.SHA256())
    enc = serialization.BestAvailableEncryption(passphrase) if passphrase else serialization.NoEncryption()
    data = pkcs12.serialize_key_and_certificates(common_name.encode("utf-8"), key, cert, None, enc)
    with open(pfx_path, "wb") as f:
        f.write(data)
