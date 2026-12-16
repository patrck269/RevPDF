"""Page placement in scene coordinates (display points)."""
from __future__ import annotations

MODES = ("single", "continuous", "two_up", "two_up_continuous")


def spreads(count: int, mode: str) -> list[list[int]]:
    """Groups of page indices shown side by side."""
    if mode in ("two_up", "two_up_continuous"):
        return [list(range(i, min(i + 2, count))) for i in range(0, count, 2)]
    return [[i] for i in range(count)]


def positions(sizes: list[tuple[float, float]], mode: str, gap: float = 12) -> tuple[list[tuple[float, float]], float, float]:
    """Return (positions per page, total width, total height) for the continuous variant of mode.

    Non-continuous modes use the same positions; the view shows one spread at a time.
    """
    groups = spreads(len(sizes), mode)
    widths = [sum(sizes[p][0] for p in g) + gap * (len(g) - 1) for g in groups]
    total_w = (max(widths) if widths else 0) + 2 * gap
    pos: list[tuple[float, float]] = [(0.0, 0.0)] * len(sizes)
    y = gap
    for g, gw in zip(groups, widths):
        x = (total_w - gw) / 2
        h = max(sizes[p][1] for p in g)
        for p in g:
            pos[p] = (x, y + (h - sizes[p][1]) / 2)
            x += sizes[p][0] + gap
        y += h + gap
    return pos, total_w, y


def spread_of(pno: int, mode: str) -> int:
    return pno // 2 if mode in ("two_up", "two_up_continuous") else pno
