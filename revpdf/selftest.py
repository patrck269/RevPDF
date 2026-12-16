"""End-to-end self test (filled in by M9)."""
from __future__ import annotations

import json
from pathlib import Path


def run(report_path: str) -> int:
    Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(report_path).write_text(json.dumps({"ok": False, "steps": [], "detail": "not implemented"}), encoding="utf-8")
    return 1
