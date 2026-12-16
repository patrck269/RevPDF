"""Password prompt."""
from __future__ import annotations

from PySide6.QtWidgets import QInputDialog, QLineEdit


def ask_password(parent, title: str, prompt: str | None = None) -> str | None:
    text, ok = QInputDialog.getText(
        parent, "Password", prompt or f"'{title}' is protected. Enter the password to open it:",
        QLineEdit.EchoMode.Password)
    return text if ok else None
