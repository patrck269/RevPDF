"""Progress callback protocol for long operations."""
from __future__ import annotations

from typing import Callable

from revpdf.core.session import CommandError

ProgressFn = Callable[[int, int], bool]  # (done, total) -> continue?


def no_progress(done: int, total: int) -> bool:
    return True


def tick(progress: ProgressFn | None, done: int, total: int) -> None:
    """Report progress; raise CommandError("Cancelled") when the caller says stop."""
    if progress is not None and not progress(done, total):
        raise CommandError("Cancelled")
