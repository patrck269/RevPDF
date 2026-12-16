"""Vendor Lucide SVG icons into revpdf/resources/icons (ISC license).

Usage: python packaging/fetch_icons.py [extra-name ...]
Names that 404 are reported with the closest names from tags.json.
"""
from __future__ import annotations

import difflib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ICONS = """
folder-open save save-all printer x undo-2 redo-2 copy search info settings zoom-in zoom-out
maximize scan move-horizontal rotate-cw rotate-ccw fullscreen hand text-cursor scan-search
chevrons-left chevron-left chevron-right chevrons-right layout-grid bookmark paperclip signature
layers text-cursor-input message-square sticky-note highlighter underline strikethrough waves
square-dashed type message-square-quote pencil minus move-up-right square circle pentagon spline
cloud stamp chevron-up palette blend pen-line layers-2 trash-2 file-plus file-minus copy-plus
arrow-down-up file-output replace split combine crop tag file-pen-line image-plus link panel-top
droplet paint-bucket hash bookmark-plus square-check circle-dot list mouse-pointer-click eraser
check dot lock lock-open shield-check id-card scan-text minimize-2 git-compare image-down
file-text file-code file-type file-plus-2 clipboard file archive list-checks book-open
file-image file-spreadsheet square-x search-x brush-cleaning columns-2 rectangle-vertical
gallery-vertical-end file-stack home refresh-cw help-circle log-out mouse-pointer chevron-down
square-mouse-pointer square-chevron-down rectangle-ellipsis sliders-horizontal a-arrow-up a-arrow-down
bold italic align-left align-center align-right align-justify external-link map-pin
""".split()

BASE = "https://unpkg.com/lucide-static@latest"
OUT = Path(__file__).resolve().parent.parent / "revpdf" / "resources" / "icons"


def get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    names = ICONS + sys.argv[1:]
    missing = []
    for n in names:
        dest = OUT / f"{n}.svg"
        if dest.exists():
            continue
        try:
            dest.write_bytes(get(f"{BASE}/icons/{n}.svg"))
        except urllib.error.HTTPError:
            missing.append(n)
    if not (OUT / "VERSION").exists() or not (OUT / "LICENSE").exists():
        pkg = json.loads(get(f"{BASE}/package.json"))
        (OUT / "VERSION").write_text(f"lucide-static {pkg['version']}\n", encoding="utf-8")
        (OUT / "LICENSE").write_bytes(get(f"{BASE}/LICENSE"))
    if missing:
        tags = json.loads(get(f"{BASE}/tags.json"))
        for n in missing:
            print(f"MISSING {n}: closest {difflib.get_close_matches(n, tags.keys(), n=4, cutoff=0.4)}")
        return 1
    print(f"{len(names)} icons ready in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
