"""Protect: redaction, sanitize, password security, certificate signatures."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from revpdf.core.ops import redact, sign
from revpdf.core.session import ChangeSet, CommandError
from revpdf.settings import settings
from revpdf.ui.tools.cert_sign_tool import CertSignTool
from revpdf.ui.tools.redact_tool import RedactTool

MODIFY = pymupdf.PDF_PERM_MODIFY


def next_signature_name(doc) -> str:
    names = {w.field_name for page in doc for w in page.widgets()}
    i = 1
    while f"Signature{i}" in names:
        i += 1
    return f"Signature{i}"


class ProtectFeature:
    def __init__(self, win):
        self.win = win
        self._register()

    def _tab(self):
        return self.win.current_tab()

    def confirm(self, text: str) -> bool:
        return QMessageBox.question(self.win, "RevPDF", text) == QMessageBox.StandardButton.Yes

    # ---------------------------------------------------------------- redaction
    def apply_redactions(self) -> bool:
        tab = self._tab()
        if tab is None:
            return False
        s = tab.session
        if not redact.pages_with_marks(s.doc):
            self.win.info("There are no areas marked for redaction.")
            return False
        msg = "This permanently removes the marked content when the file is saved."
        if s.has_signatures:
            msg += "\n\nExisting signatures will become invalid."
        if not self.confirm(msg + "\n\nApply redactions now?"):
            return False
        ok = self.win.run_long("Applying redactions…",
                               lambda p: s.execute("Apply Redactions", lambda d: redact.apply(d, p)) or True)
        if ok:
            s.needs_rewrite = True
            self.win.status("Redactions applied. Save the file to remove the content permanently.")
        return bool(ok)

    def find_redact(self) -> None:
        from revpdf.ui.dialogs.find_redact import FindRedactDialog

        FindRedactDialog(self.win, self._tab()).exec()

    def sanitize(self) -> None:
        from revpdf.ui.dialogs.sanitize import SanitizeDialog

        tab = self._tab()
        dlg = SanitizeDialog(self.win)
        if not dlg.exec():
            return
        flags = dlg.flags()
        if self.win.run_command("Sanitize Document", lambda d: redact.sanitize(d, **flags)):
            tab.session.needs_rewrite = True
            self.win.status("Hidden information removed. Save the file to make it permanent.")

    # ---------------------------------------------------------------- security
    def security(self) -> None:
        from revpdf.ui.dialogs.security import SecurityDialog

        SecurityDialog(self.win, self._tab()).exec()
        self.win.refresh_actions()

    # ---------------------------------------------------------------- signatures
    def sign_request(self, pno: int, rect, field: str | None) -> None:
        from revpdf.ui.dialogs.sign import SignDialog

        dlg = SignDialog(self.win)
        if not dlg.exec() or dlg.request is None:
            return
        self.sign(pno, rect, field, dlg.request)

    def sign(self, pno: int, rect, field: str | None, req) -> bool:
        tab = self._tab()
        s = tab.session
        if s.is_dirty and s.needs_rewrite:
            self.win.warn("Save the document first: pending redactions or sanitizing must be written before signing.")
            return False
        try:
            signer = sign.make_signer(req.identity)
        except CommandError as e:
            self.win.warn(str(e))
            return False
        name = field or next_signature_name(s.doc)
        tsa = settings.tsa_url
        password = s.password

        def fn(in_path, out_path):
            sign.sign_file(in_path, out_path, signer=signer, field_name=name, pno=pno, rect_pdf=rect,
                           reason=req.reason, location=req.location, image_png=req.image_png, tsa_url=tsa,
                           certify=req.certify, password=password)

        try:
            s.execute_external("Sign", fn, ChangeSet(pages=frozenset({pno}), fields=True, annots=True))
        except CommandError as e:
            self.win.warn(f"Signing failed: {e}")
            return False
        s.has_signatures = True
        self.win.set_tool(None)
        self.win.status(f"Signed as {req.identity.subject}. Save to keep the signature.")
        panel = getattr(self.win, "signatures_panel", None)
        if panel is not None:
            panel.on_tab(tab)
        return True

    def validate(self) -> None:
        self.win.signatures_dock.show()
        self.win.signatures_dock.raise_()
        self.win.signatures_panel.validate()

    def create_id(self) -> None:
        from revpdf.ui.dialogs.create_id import CreateIdDialog

        CreateIdDialog(self.win).exec()

    # ---------------------------------------------------------------- registration
    def _register(self) -> None:
        win, A = self.win, self.win.action
        M = "Protect"
        win.make_tool_action(M, "Protect/Redaction", "&Mark for Redaction", "square-x", RedactTool, perm=MODIFY,
                             tip="Drag over text, or Ctrl+drag an area, to mark it for redaction")
        win.add_action(M, "Protect/Redaction", A("&Find Text && Redact…", "search-x", None, self.find_redact),
                       perm=MODIFY)
        win.add_action(M, "Protect/Redaction", A("&Apply Redactions", "eraser", None, self.apply_redactions),
                       perm=MODIFY)
        win.add_action(M, "Protect", A("&Sanitize Document…", "brush-cleaning", None, self.sanitize), perm=MODIFY,
                       separator_before=True)
        win.add_action(M, "Protect", A("Se&curity…", "lock", None, self.security), separator_before=True)

        def sign_factory(w):
            return CertSignTool(w, self.sign_request)

        win.make_tool_action(M, "Protect", "&Digitally Sign", "signature", sign_factory, perm=MODIFY,
                             tip="Sign with a certificate: drag a rectangle or click an empty signature field")
        win.add_action(M, "Protect", A("&Validate Signatures", "shield-check", None, self.validate))
        win.add_action(M, "Protect", A("Create Digital &ID…", "id-card", None, self.create_id), needs_doc=False)

        from revpdf.ui.panels.signatures import SignaturesPanel

        win.signatures_panel = SignaturesPanel(win)
        win.signatures_dock = win.add_dock("Signatures", win.signatures_panel, Qt.DockWidgetArea.LeftDockWidgetArea,
                                           "signature")


def register(win) -> None:
    win.protect = ProtectFeature(win)
