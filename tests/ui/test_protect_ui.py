import pymupdf
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from revpdf.core.ops import redact, sign
from revpdf.ui.dialogs.find_redact import FindRedactDialog
from revpdf.ui.dialogs.security import SecurityDialog
from revpdf.ui.dialogs.sign import SignRequest
from revpdf.ui.tools.redact_tool import RedactTool
from tests.ui.conftest import settle


def test_redact_tool_mark_and_apply(win, qtbot, sample_pdf, monkeypatch):
    tab = win.open_path(sample_pdf)
    v = tab.view
    v.set_zoom(1.5)
    v.goto(0)
    settle(qtbot, v)
    win.set_tool(RedactTool(win))
    r = v.doc[0].search_for("beta")[0]
    vr = v.pdf_rect_to_view(0, r)
    a = QPoint(int(vr.left()) + 1, int(vr.center().y()))
    b = QPoint(int(vr.right()) - 1, int(vr.center().y()))
    vp = v.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
    assert redact.pages_with_marks(tab.session.doc) == [0]
    monkeypatch.setattr(win.protect, "confirm", lambda text: True)
    assert win.protect.apply_redactions()
    assert "beta" not in tab.session.doc[0].get_text()
    assert tab.session.needs_rewrite and tab.session.can_undo


def test_find_redact_dialog_marks(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    dlg = FindRedactDialog(win, tab)
    dlg.phrases.setPlainText("gamma")
    dlg.search()
    assert len(dlg.hits) == 3
    dlg.mark_checked()
    assert redact.pages_with_marks(tab.session.doc) == [0, 1, 2]


def test_security_dialog_sets_pending_security(win, qtbot, encrypted_pdf, monkeypatch):
    monkeypatch.setattr(win, "password_prompt", lambda title: (lambda: "u"))
    tab = win.open_path(encrypted_pdf)
    assert tab.session.auth_level == 2
    dlg = SecurityDialog(win, tab)
    assert not dlg.enc_box.isEnabled()
    dlg.owner_entry.setText("o")
    dlg._unlock()
    assert dlg.enc_box.isEnabled() and tab.session.auth_level == 4
    dlg.user_pw.setText("new")
    dlg.user_pw2.setText("new")
    dlg.owner_pw.setText("owner2")
    dlg.owner_pw2.setText("owner2")
    dlg._apply()
    assert tab.session.security is not None and tab.session.is_dirty


def test_sign_and_validate_panel(win, qtbot, sample_pdf, tmp_path):
    pfx = tmp_path / "id.pfx"
    sign.create_self_signed(str(pfx), b"pw1234", common_name="Panel Signer")
    tab = win.open_path(sample_pdf)
    req = SignRequest(sign.Identity("pfx", str(pfx), b"pw1234", None, "Panel Signer"), "Approve", "", None, False)
    assert win.protect.sign(0, pymupdf.Rect(72, 600, 272, 660), None, req)
    assert tab.session.has_signatures
    names = [w.field_name for w in tab.session.doc[0].widgets()]
    assert names == ["Signature1"]
    win.signatures_panel.validate()
    res = win.signatures_panel.results
    assert len(res) == 1 and res[0].level == "yellow"
