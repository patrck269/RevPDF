"""Password security settings applied when the session saves."""
from __future__ import annotations

import pymupdf

from revpdf.core.session import CommandError, SecuritySettings

PERMISSIONS = [
    (pymupdf.PDF_PERM_PRINT, "Printing"),
    (pymupdf.PDF_PERM_PRINT_HQ, "High-quality printing"),
    (pymupdf.PDF_PERM_MODIFY, "Changing the document"),
    (pymupdf.PDF_PERM_COPY, "Copying text and images"),
    (pymupdf.PDF_PERM_ANNOTATE, "Commenting"),
    (pymupdf.PDF_PERM_FORM, "Filling in form fields"),
    (pymupdf.PDF_PERM_ASSEMBLE, "Page extraction and assembly"),
    (pymupdf.PDF_PERM_ACCESSIBILITY, "Accessibility (screen readers)"),
]
ALL_PERMS = 0
for _bit, _ in PERMISSIONS:
    ALL_PERMS |= _bit


def encrypt_settings(user_pw: str, owner_pw: str, permissions: int, aes256: bool = True) -> SecuritySettings:
    if not user_pw and not owner_pw:
        raise CommandError("Enter an open password, a permissions password, or both")
    if user_pw and owner_pw and user_pw == owner_pw:
        raise CommandError("The open password and the permissions password must be different")
    owner = owner_pw or user_pw
    return SecuritySettings(
        encryption=pymupdf.PDF_ENCRYPT_AES_256 if aes256 else pymupdf.PDF_ENCRYPT_AES_128,
        user_pw=user_pw or None,
        owner_pw=owner,
        permissions=permissions if owner_pw else ALL_PERMS,
    )


def remove_settings() -> SecuritySettings:
    return SecuritySettings(pymupdf.PDF_ENCRYPT_NONE, None, None, -1)


def describe(doc) -> str:
    enc = (doc.metadata or {}).get("encryption")
    return enc or "No security"
