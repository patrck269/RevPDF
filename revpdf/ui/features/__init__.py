"""Feature modules; each may define register(win). Order = menu/toolbar order."""
from __future__ import annotations

import importlib

FEATURES = ["file", "view", "comment", "organize", "edit", "forms", "fillsign", "protect", "convert"]


def register_all(win) -> None:
    for name in FEATURES:
        mod = importlib.import_module(f"revpdf.ui.features.{name}")
        reg = getattr(mod, "register", None)
        if reg is not None:
            reg(win)
