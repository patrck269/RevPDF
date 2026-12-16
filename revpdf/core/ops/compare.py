"""Compare two PDFs: page alignment plus word diff, rendered as a side-by-side report PDF."""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field

import pymupdf

from revpdf.core.progress import ProgressFn, tick

RED = (1, 0, 0)
GREEN = (0, 0.7, 0)
REPORT_W, REPORT_H = 792, 612        # Letter landscape
MARGIN, HEADER = 24, 40
SIMILAR = 0.5                         # min word-level similarity for two pages to be "the same page"


@dataclass
class _Stats:
    compared: int = 0
    changed_pages: int = 0
    inserted_pages: int = 0
    deleted_pages: int = 0
    inserted_words: int = 0
    deleted_words: int = 0
    changed_words: int = 0
    changed_list: list[tuple[int, int]] = field(default_factory=list)


def _norm(page: pymupdf.Page) -> list[str]:
    return page.get_text().split()


def _align(old_t: list[list[str]], new_t: list[list[str]]) -> list[tuple[int | None, int | None]]:
    """Order-preserving page alignment: (old, new), (old, None) = deleted, (None, new) = inserted."""
    keys_old = [" ".join(t) for t in old_t]
    keys_new = [" ".join(t) for t in new_t]
    out: list[tuple[int | None, int | None]] = []
    sm = difflib.SequenceMatcher(None, keys_old, keys_new, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.extend(zip(range(i1, i2), range(j1, j2)))
            continue
        j = j1
        for i in range(i1, i2):
            match = None
            for k in range(j, j2):
                if difflib.SequenceMatcher(None, old_t[i], new_t[k], autojunk=False).ratio() >= SIMILAR:
                    match = k
                    break
            if match is None:
                out.append((i, None))
            else:
                out.extend((None, k) for k in range(j, match))
                out.append((i, match))
                j = match + 1
        out.extend((None, k) for k in range(j, j2))
    return out


def _line_rects(words: list[tuple], lo: int, hi: int) -> list[pymupdf.Rect]:
    """Union of word boxes [lo, hi) per text line (unrotated page space)."""
    rects: dict[tuple[int, int], pymupdf.Rect] = {}
    for w in words[lo:hi]:
        key = (w[5], w[6])
        r = pymupdf.Rect(w[:4])
        rects[key] = rects[key] | r if key in rects else r
    return list(rects.values())


def _placement(page: pymupdf.Page, area: pymupdf.Rect) -> tuple[float, float, float]:
    """Scale and offset show_pdf_page uses to fit the page (display orientation) into area."""
    pw, ph = page.rect.width, page.rect.height
    s = min(area.width / pw, area.height / ph)
    ox = area.x0 + (area.width - pw * s) / 2
    oy = area.y0 + (area.height - ph * s) / 2
    return s, ox, oy


def _mark(out_page: pymupdf.Page, src: pymupdf.Page, area: pymupdf.Rect, rects, color) -> None:
    s, ox, oy = _placement(src, area)
    for d in rects:  # source pages have no /Rotate (see compare), so page space == display space
        box = pymupdf.Rect(ox + d.x0 * s, oy + d.y0 * s, ox + d.x1 * s, oy + d.y1 * s) + (-1, -1, 1, 1)
        out_page.draw_rect(box, color=color, fill=color, fill_opacity=0.3, width=0.5)


def _halves() -> tuple[pymupdf.Rect, pymupdf.Rect]:
    mid = REPORT_W / 2
    left = pymupdf.Rect(MARGIN, HEADER, mid - MARGIN / 2, REPORT_H - MARGIN)
    right = pymupdf.Rect(mid + MARGIN / 2, HEADER, REPORT_W - MARGIN, REPORT_H - MARGIN)
    return left, right


def _header(page: pymupdf.Page, rect: pymupdf.Rect, text: str, color=(0, 0, 0)) -> None:
    page.insert_textbox(pymupdf.Rect(rect.x0, 12, rect.x1, HEADER - 4), text, fontsize=10,
                        fontname="helv", color=color, align=pymupdf.TEXT_ALIGN_CENTER)
    page.draw_rect(rect, color=(0.75, 0.75, 0.75), width=0.5)


def compare(old: bytes, new: bytes, progress: ProgressFn | None, *,
            old_title: str = "Old document", new_title: str = "New document") -> bytes:
    a = pymupdf.open(stream=old, filetype="pdf")
    b = pymupdf.open(stream=new, filetype="pdf")
    out = pymupdf.open()
    try:
        for d in (a, b):  # private in-memory copies: bake /Rotate into the content
            for p in d:
                if p.rotation:
                    p.remove_rotation()
        old_t = [_norm(p) for p in a]
        new_t = [_norm(p) for p in b]
        pairs = _align(old_t, new_t)
        st = _Stats()
        left, right = _halves()
        total = len(pairs)
        for n, (i, j) in enumerate(pairs):
            tick(progress, n, total)
            page = out.new_page(width=REPORT_W, height=REPORT_H)
            if i is not None:
                page.show_pdf_page(left, a, i)
            if j is not None:
                page.show_pdf_page(right, b, j)
            if j is None:
                st.deleted_pages += 1
                _header(page, left, f"Deleted page: {old_title}, page {i + 1}", RED)
                continue
            if i is None:
                st.inserted_pages += 1
                _header(page, right, f"Inserted page: {new_title}, page {j + 1}", GREEN)
                continue
            st.compared += 1
            pa, pb = a[i], b[j]
            wa = pa.get_text("words", sort=True)
            wb = pb.get_text("words", sort=True)
            sm = difflib.SequenceMatcher(None, [w[4] for w in wa], [w[4] for w in wb], autojunk=False)
            dels, ins = [], []
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op == "equal":
                    continue
                if op == "replace":
                    common = min(i2 - i1, j2 - j1)
                    st.changed_words += common
                    st.deleted_words += (i2 - i1) - common
                    st.inserted_words += (j2 - j1) - common
                elif op == "delete":
                    st.deleted_words += i2 - i1
                else:
                    st.inserted_words += j2 - j1
                dels += _line_rects(wa, i1, i2)
                ins += _line_rects(wb, j1, j2)
            changed = bool(dels or ins)
            if changed:
                st.changed_pages += 1
                st.changed_list.append((i + 1, j + 1))
            state = "changed" if changed else "no differences"
            _header(page, left, f"{old_title}, page {i + 1}")
            _header(page, right, f"{new_title}, page {j + 1} ({state})")
            _mark(page, pa, left, dels, RED)
            _mark(page, pb, right, ins, GREEN)
        tick(progress, total, total)
        summary = out.new_page(0, width=REPORT_W, height=REPORT_H)
        _write_summary(summary, st, old_title, new_title, a.page_count, b.page_count)
        return out.tobytes(garbage=3, deflate=True)
    finally:
        a.close()
        b.close()
        out.close()


def _write_summary(page: pymupdf.Page, st: _Stats, old_title: str, new_title: str,
                   old_pages: int, new_pages: int) -> None:
    lines = [
        f"Old: {old_title} ({old_pages} pages)",
        f"New: {new_title} ({new_pages} pages)",
        "",
        f"Pages compared: {st.compared}",
        f"Changed pages: {st.changed_pages}",
        f"Inserted pages: {st.inserted_pages}",
        f"Deleted pages: {st.deleted_pages}",
        "",
        f"Changed words: {st.changed_words}",
        f"Inserted words: {st.inserted_words}",
        f"Deleted words: {st.deleted_words}",
    ]
    if st.changed_list:
        shown = ", ".join(f"{o}->{n}" for o, n in st.changed_list[:40])
        more = " ..." if len(st.changed_list) > 40 else ""
        lines += ["", f"Changed pages (old->new): {shown}{more}"]
    page.insert_text((MARGIN * 2, 72), "Comparison summary", fontsize=20, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(MARGIN * 2, 96, REPORT_W - MARGIN * 2, REPORT_H - MARGIN),
                        "\n".join(lines), fontsize=12, fontname="helv")
    y = REPORT_H - MARGIN - 14
    page.draw_rect(pymupdf.Rect(MARGIN * 2, y, MARGIN * 2 + 12, y + 10), color=RED, fill=RED, fill_opacity=0.3)
    page.insert_text((MARGIN * 2 + 18, y + 9), "Deleted or changed (old)", fontsize=9)
    x = MARGIN * 2 + 180
    page.draw_rect(pymupdf.Rect(x, y, x + 12, y + 10), color=GREEN, fill=GREEN, fill_opacity=0.3)
    page.insert_text((x + 18, y + 9), "Inserted or changed (new)", fontsize=9)
