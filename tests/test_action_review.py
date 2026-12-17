import threading

from core.desktop import action_review


def test_desktop_action_review_cancel_does_not_run_action():
    ran = threading.Event()
    hidden = threading.Event()
    shown = []

    result = action_review.request(
        key="test-cancel",
        title="Click Save",
        detail="Review the selected control.",
        run=lambda: (ran.set() or "Completed"),
        show=lambda title, detail: shown.append((title, detail)),
        hide=hidden.set,
    )

    assert result.startswith("[DESKTOP_REVIEW_PENDING]")
    assert shown == [("Click Save", "Review the selected control.")]
    action_review.resolve(False)

    assert hidden.is_set()
    assert not ran.is_set()


def test_desktop_action_review_confirm_runs_work_on_worker_thread():
    ran = threading.Event()
    hidden = threading.Event()

    result = action_review.request(
        key="test-confirm",
        title="Click Save",
        detail="Confirm the selected control.",
        run=lambda: (ran.set() or "Completed"),
        show=lambda _title, _detail: None,
        hide=hidden.set,
    )

    assert result.startswith("[DESKTOP_REVIEW_PENDING]")
    action_review.resolve(True)

    assert hidden.wait(1.0)
    assert ran.wait(1.0)


def test_only_one_desktop_review_can_be_pending():
    action_review.request(
        key="first",
        title="First action",
        detail="First review.",
        run=lambda: "done",
        show=lambda _title, _detail: None,
        hide=lambda: None,
    )

    second = action_review.request(
        key="second",
        title="Second action",
        detail="Second review.",
        run=lambda: "done",
        show=lambda _title, _detail: None,
        hide=lambda: None,
    )

    assert "already pending" in second
    action_review.resolve(False)
