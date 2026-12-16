"""Filesystem locations: bundled resources and per-user data."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def _resources_base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "revpdf" / "resources"  # type: ignore[attr-defined]
    return Path(__file__).parent / "resources"


def resource_path(*parts: str) -> str:
    return str(_resources_base().joinpath(*parts))


def _ensure(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def user_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return _ensure(Path(base) / "RevPDF")


def sessions_dir() -> Path:
    return _ensure(user_data_dir() / "sessions")


def signatures_dir() -> Path:
    return _ensure(user_data_dir() / "signatures")


def tessdata_dir() -> Path:
    target = _ensure(user_data_dir() / "tessdata")
    bundled = Path(resource_path("vendor", "tessdata"))
    if bundled.is_dir():
        for f in bundled.glob("*.traineddata"):
            dest = target / f.name
            if not dest.exists():
                shutil.copyfile(f, dest)
    return target


def gs_exe() -> str:
    return resource_path("vendor", "gs", "gswin64c.exe")
