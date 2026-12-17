import threading
import time

from core.desktop.ui_automation import UIAutomationEngine


def engine_with_last_external(hwnd, pid, captured_at=None):
    engine = object.__new__(UIAutomationEngine)
    engine._foreground_lock = threading.Lock()
    engine._last_external_window = (
        hwnd,
        pid,
        time.monotonic() if captured_at is None else captured_at,
    )
    return engine


def test_remembered_external_target_requires_exact_window_and_process():
    engine = engine_with_last_external(1001, 2002)

    assert engine._is_recent_external_target(1001, 2002)
    assert not engine._is_recent_external_target(1003, 2002)
    assert not engine._is_recent_external_target(1001, 2004)


def test_remembered_external_target_expires_after_five_minutes():
    engine = engine_with_last_external(1001, 2002, time.monotonic() - 301)

    assert not engine._is_recent_external_target(1001, 2002)


def test_missing_external_window_context_is_never_accepted():
    engine = engine_with_last_external(1001, 2002)
    engine._last_external_window = None

    assert not engine._is_recent_external_target(1001, 2002)
