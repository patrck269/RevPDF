"""Typed accessors over QSettings("RevPDF", "RevPDF").

Tests set REVPDF_SETTINGS_INI to keep settings out of the registry.
"""
from __future__ import annotations

import getpass
import json
import os
from typing import Any

from PySide6.QtCore import QByteArray, QSettings

_MAX_RECENT = 15


def _qs() -> QSettings:
    ini = os.environ.get("REVPDF_SETTINGS_INI")
    if ini:
        return QSettings(ini, QSettings.Format.IniFormat)
    return QSettings("RevPDF", "RevPDF")


def _bool(v: Any, default: bool) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def _get(self, key: str, default: Any = None) -> Any:
        return _qs().value(key, default)

    def _set(self, key: str, value: Any) -> None:
        s = _qs()
        s.setValue(key, value)
        s.sync()

    # --- simple string/int/bool keys --------------------------------------------
    @property
    def author(self) -> str:
        return str(self._get("author", "") or getpass.getuser())

    @author.setter
    def author(self, v: str) -> None:
        self._set("author", v)

    @property
    def default_zoom(self) -> str:
        return str(self._get("default_zoom", "fit_width"))

    @default_zoom.setter
    def default_zoom(self, v: str) -> None:
        self._set("default_zoom", v)

    @property
    def default_layout(self) -> str:
        return str(self._get("default_layout", "continuous"))

    @default_layout.setter
    def default_layout(self, v: str) -> None:
        self._set("default_layout", v)

    @property
    def forms_js(self) -> bool:
        return _bool(self._get("forms_js"), True)

    @forms_js.setter
    def forms_js(self, v: bool) -> None:
        self._set("forms_js", bool(v))

    @property
    def highlight_fields(self) -> bool:
        return _bool(self._get("highlight_fields"), True)

    @highlight_fields.setter
    def highlight_fields(self, v: bool) -> None:
        self._set("highlight_fields", bool(v))

    @property
    def ocr_language(self) -> str:
        return str(self._get("ocr_language", "eng"))

    @ocr_language.setter
    def ocr_language(self, v: str) -> None:
        self._set("ocr_language", v)

    @property
    def tsa_url(self) -> str:
        return str(self._get("tsa_url", "") or "")

    @tsa_url.setter
    def tsa_url(self, v: str) -> None:
        self._set("tsa_url", v)

    @property
    def print_dpi(self) -> int:
        try:
            return int(self._get("print_dpi", 300))
        except (TypeError, ValueError):
            return 300

    @print_dpi.setter
    def print_dpi(self, v: int) -> None:
        self._set("print_dpi", int(v))

    # --- recent files -------------------------------------------------------------
    @property
    def recent_files(self) -> list[str]:
        raw = self._get("recent_files", "[]")
        try:
            data = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except ValueError:
            data = []
        return [str(p) for p in data][:_MAX_RECENT]

    def add_recent(self, path: str) -> None:
        path = os.path.abspath(path)
        items = [p for p in self.recent_files if os.path.normcase(p) != os.path.normcase(path)]
        items.insert(0, path)
        self._set("recent_files", json.dumps(items[:_MAX_RECENT]))

    def clear_recent(self) -> None:
        self._set("recent_files", "[]")

    # --- per-tool styles ----------------------------------------------------------
    def tool_style(self, tool: str) -> dict | None:
        raw = self._get(f"tool_styles/{tool}")
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None

    def set_tool_style(self, tool: str, style: dict) -> None:
        self._set(f"tool_styles/{tool}", json.dumps(style))

    # --- window state -------------------------------------------------------------
    def window_geometry(self) -> QByteArray | None:
        v = self._get("window_geometry")
        return v if isinstance(v, QByteArray) else None

    def set_window_geometry(self, v: QByteArray) -> None:
        self._set("window_geometry", v)

    def window_state(self) -> QByteArray | None:
        v = self._get("window_state")
        return v if isinstance(v, QByteArray) else None

    def set_window_state(self, v: QByteArray) -> None:
        self._set("window_state", v)


settings = Settings()
