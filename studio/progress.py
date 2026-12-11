"""Live progress for the web app.

Pipeline stages call `update(fraction)` as they go. The web app's worker threads
install a hook so the Library and Review screens can show a progress bar; on the
command line there is no hook and these calls do nothing.
"""

from __future__ import annotations

import threading
from typing import Callable

_local = threading.local()


def set_hook(fn: Callable[[float], None] | None) -> None:
    _local.hook = fn


def active() -> bool:
    return getattr(_local, "hook", None) is not None


def update(fraction: float) -> None:
    hook = getattr(_local, "hook", None)
    if hook:
        hook(max(0.0, min(1.0, fraction)))
