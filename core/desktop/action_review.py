"""
core/desktop/action_review.py — Human review gate for reversible desktop actions.

Separate from core.confirm: that module is reserved for irreversible operations.
This gate reviews a specific desktop target, then runs the action on a worker
thread only after the user explicitly chooses CONFIRM.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

TIMEOUT_SECONDS = 60.0


@dataclass
class _PendingDesktopReview:
    key: str
    title: str
    detail: str
    run: Callable[[], str]
    hide: Callable[[], None]
    log: Optional[Callable[[str], None]]
    created_at: float


_pending: Optional[_PendingDesktopReview] = None
_lock = threading.Lock()


def _log(callback: Optional[Callable[[str], None]], message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass


def request(
    key: str,
    title: str,
    detail: str,
    run: Callable[[], str],
    show: Callable[[str, str], None],
    hide: Callable[[], None],
    log: Optional[Callable[[str], None]] = None,
) -> str:
    """Park one reversible desktop action behind a UI-owned review decision."""
    global _pending

    if not callable(show) or not callable(hide):
        return (
            f"I cannot review '{title}' because the desktop review interface is "
            "unavailable. No desktop action was performed."
        )

    with _lock:
        if _pending and time.monotonic() - _pending.created_at <= TIMEOUT_SECONDS:
            return (
                f"A desktop action review is already pending for '{_pending.title}'. "
                "Resolve it before requesting another action."
            )
        _pending = _PendingDesktopReview(
            key=str(key)[:96],
            title=str(title)[:120],
            detail=str(detail)[:400],
            run=run,
            hide=hide,
            log=log,
            created_at=time.monotonic(),
        )

    try:
        show(str(title)[:120], str(detail)[:400])
    except Exception as exc:
        with _lock:
            _pending = None
        return f"Could not display desktop action review: {exc}. No action was performed."

    _log(log, f"SYS: Desktop action awaiting review — {title}")
    return (
        f"[DESKTOP_REVIEW_PENDING] A review prompt is on screen for: {title}. "
        "Ask the user to confirm or cancel it. Do not claim the action has happened."
    )


def resolve(accepted: bool) -> None:
    """Resolve the current review and run accepted work outside the Qt thread."""
    global _pending

    with _lock:
        pending, _pending = _pending, None

    if pending is None:
        return

    try:
        pending.hide()
    except Exception:
        pass

    if time.monotonic() - pending.created_at > TIMEOUT_SECONDS:
        _log(pending.log, f"SYS: Desktop action review expired — {pending.title}")
        return

    if not accepted:
        _log(pending.log, f"SYS: Desktop action cancelled — {pending.title}")
        return

    def _worker() -> None:
        try:
            result = pending.run() or "Completed."
            _log(pending.log, f"SYS: Desktop action reviewed — {pending.title}. {result}")
        except Exception as exc:
            _log(pending.log, f"ERR: Desktop action failed — {pending.title}: {exc}")

    threading.Thread(
        target=_worker,
        daemon=True,
        name=f"desktop-review-{pending.key}",
    ).start()


def pending_title() -> str:
    """Return the active review title, or an empty string when none is pending."""
    with _lock:
        if _pending is None:
            return ""
        if time.monotonic() - _pending.created_at > TIMEOUT_SECONDS:
            return ""
        return _pending.title


def cancel_pending() -> None:
    """Discard pending work during application shutdown; never execute it."""
    global _pending
    with _lock:
        pending, _pending = _pending, None
    if pending is not None:
        try:
            pending.hide()
        except Exception:
            pass
        _log(pending.log, f"SYS: Desktop action review discarded — {pending.title}")
