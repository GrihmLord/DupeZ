"""Offscreen diagnostics lifecycle checks; no system checks or drivers run."""

from __future__ import annotations

import os
from threading import Event, get_ident
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from app.core.diagnostics import CheckResult, CheckStatus
from app.gui.diagnostics_dialog import DiagnosticsDialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait(qapp, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert predicate(), "diagnostics lifecycle did not reach the expected state"


def test_slow_checks_leave_ui_responsive_and_publish_progress(qapp):
    entered = Event()
    release = Event()
    ticks = []
    worker_threads = []
    main_thread = get_ident()
    result = CheckResult("Network", CheckStatus.WARN, "target 192.168.1.55")

    def runner(*, should_cancel, on_result):
        worker_threads.append(get_ident())
        on_result(result)
        entered.set()
        assert release.wait(3)
        return [result]

    dialog = DiagnosticsDialog([])
    try:
        assert dialog.start_checks(runner)
        dialog.show()
        QTimer.singleShot(0, lambda: ticks.append("responsive"))
        _wait(qapp, lambda: entered.is_set() and ticks and "Network" in dialog.report_view.toPlainText())
        assert len(worker_threads) == 1
        assert worker_threads[0] != main_thread
        assert not dialog._results_ready
        assert not dialog.copy_button.isEnabled()
        assert "192.168.1.55" not in dialog.report_view.toPlainText()
        assert not dialog.start_checks(runner)
        release.set()
        _wait(qapp, lambda: dialog._results_ready)
        assert dialog.copy_button.isEnabled()
        assert dialog.save_button.isEnabled()
        assert dialog._results == [result]
        assert "Running" not in dialog.report_view.toPlainText()
    finally:
        release.set()
        dialog.close()
        dialog._check_thread.join(3)


@pytest.mark.parametrize("outcome", ["complete", "error"])
def test_progress_bursts_preserve_reading_position_and_render_once(qapp, outcome):
    rows = [
        CheckResult(f"Check {index}", CheckStatus.WARN, 'details {"token": "sample value"}')
        for index in range(55)
    ]
    dialog = DiagnosticsDialog([])
    try:
        dialog.show()
        dialog._set_results_ready(False)
        changes = []
        dialog.report_view.textChanged.connect(lambda: changes.append(True))
        for row in rows[:50]:
            dialog._check_messages.put(("progress", row))
        dialog._poll_checks()
        dialog._poll_checks()
        assert len(changes) == 1
        assert "50 warnings" in dialog.report_heading.text()
        assert dialog.report_view.find("Check 20")
        scrollbar = dialog.report_view.verticalScrollBar()
        position = scrollbar.value()
        assert position > 0

        for row in rows[50:]:
            dialog._check_messages.put(("progress", row))
        dialog._check_messages.put((outcome, rows if outcome == "complete" else "RuntimeError"))
        dialog._poll_checks()

        assert len(changes) == 2
        assert scrollbar.value() == position
        assert dialog.report_view.textCursor().selectedText() == "Check 20"
        visible = dialog.report_view.toPlainText()
        assert visible.count("[WARN]") == len(rows)
        assert "Check 54" in visible
        assert "sample value" not in visible
        assert ("incomplete" in visible) == (outcome == "error")
        assert dialog.copy_button.isEnabled() == (outcome == "complete")
        assert dialog.save_button.isEnabled() == (outcome == "complete")
    finally:
        dialog.close()


def test_retry_replaces_failed_check_results_and_blocks_duplicate_runs(qapp):
    runs = []
    release = Event()
    fresh = CheckResult("Fresh result", CheckStatus.PASS, "ready")

    def runner(*, should_cancel, on_result):
        runs.append("started")
        if len(runs) == 1:
            on_result(CheckResult("Old result", CheckStatus.WARN, "partial"))
            raise RuntimeError("synthetic check failure")
        assert release.wait(3)
        return [fresh]

    dialog = DiagnosticsDialog([])
    try:
        dialog.show()
        dialog.start_checks(runner)
        _wait(qapp, lambda: not dialog._checks_pending)
        assert "Old result" in dialog.report_view.toPlainText()
        assert dialog.run_again_button.isEnabled()
        dialog.run_again_button.click()
        assert not dialog.run_again_button.isEnabled()
        assert not dialog.copy_button.isEnabled()
        assert not dialog.save_button.isEnabled()
        dialog.run_again_button.click()
        release.set()
        _wait(qapp, lambda: dialog._results_ready)
        assert len(runs) == 2
        assert dialog._results == [fresh]
        assert "Old result" not in dialog.report_view.toPlainText()
        assert "Fresh result" in dialog.report_view.toPlainText()
        assert "1 passed" in dialog.report_heading.text()
        assert dialog.run_again_button.isEnabled()
    finally:
        release.set()
        dialog.close()
        dialog._check_thread.join(3)


def test_worker_start_failure_does_not_leave_checks_stuck(qapp, monkeypatch):
    from app.gui import diagnostics_dialog

    class UnstartableThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            raise RuntimeError("token=private")

    monkeypatch.setattr(diagnostics_dialog, "Thread", UnstartableThread)
    dialog = DiagnosticsDialog([])
    try:
        assert dialog.start_checks(lambda **kwargs: [])
        _wait(qapp, lambda: not dialog._checks_pending)
        assert not dialog._results_ready
        assert "failed" in dialog.action_status.text().lower()
        assert "private" not in dialog.action_status.text()
        assert not dialog._check_timer.isActive()
    finally:
        dialog.close()


@pytest.mark.parametrize("close_method", ["close", "accept", "reject"])
def test_close_cancels_and_discards_late_results(qapp, close_method):
    entered = Event()
    release = Event()
    observed_cancel = []
    result = CheckResult("Late result", CheckStatus.PASS, "must not publish")

    def runner(*, should_cancel, on_result):
        entered.set()
        assert release.wait(3)
        observed_cancel.append(should_cancel())
        on_result(result)
        return [result]

    dialog = DiagnosticsDialog([])
    try:
        dialog.start_checks(runner)
        dialog.show()
        _wait(qapp, entered.is_set)
        getattr(dialog, close_method)()
        assert not dialog._check_timer.isActive()
        release.set()
        dialog._check_thread.join(3)
        assert not dialog._check_thread.is_alive()
        dialog._poll_checks()
        assert observed_cancel == [True]
        assert dialog._results == []
        assert not dialog._results_ready
        assert "canceled" in dialog.action_status.text()
        assert "Late result" not in dialog.report_view.toPlainText()
    finally:
        release.set()
        dialog.close()
        dialog._check_thread.join(3)


def test_reopen_waits_for_cancelled_worker_without_overlap(qapp):
    entered = Event()
    release = Event()
    old_cancelled = []
    new_runs = []
    fresh = CheckResult("Fresh run", CheckStatus.PASS, "ready")

    def old_runner(*, should_cancel, on_result):
        entered.set()
        assert release.wait(3)
        old_cancelled.append(should_cancel())
        return [CheckResult("Stale run", CheckStatus.PASS, "discard")]

    def new_runner(*, should_cancel, on_result):
        new_runs.append("started")
        assert not should_cancel()
        on_result(fresh)
        return [fresh]

    dialog = DiagnosticsDialog([])
    try:
        dialog.start_checks(old_runner)
        dialog.show()
        _wait(qapp, entered.is_set)
        old_thread = dialog._check_thread
        dialog.close()
        assert dialog.start_checks(new_runner)
        dialog.show()
        assert not dialog.start_checks(new_runner)
        dialog._poll_checks()
        assert dialog._check_thread is old_thread
        assert new_runs == []
        assert "previous check" in dialog.report_view.toPlainText()
        release.set()
        _wait(qapp, lambda: dialog._results_ready)
        assert not old_thread.is_alive()
        assert old_cancelled == [True]
        assert new_runs == ["started"]
        assert dialog._results == [fresh]
        assert "Stale" not in dialog.report_view.toPlainText()
    finally:
        release.set()
        dialog.close()
        dialog._check_thread.join(3)


def test_destroying_dialog_cancels_worker_without_qt_access(qapp):
    entered = Event()
    release = Event()
    observed_cancel = []

    def runner(*, should_cancel, on_result):
        entered.set()
        assert release.wait(3)
        observed_cancel.append(should_cancel())
        on_result(CheckResult("Late", CheckStatus.PASS, "discard"))
        return []

    dialog = DiagnosticsDialog([])
    dialog.start_checks(runner)
    worker = dialog._check_thread
    try:
        _wait(qapp, entered.is_set)
        sip.delete(dialog)
        release.set()
        worker.join(3)
        qapp.processEvents()
        assert not worker.is_alive()
        assert observed_cancel == [True]
    finally:
        release.set()
        worker.join(3)
        if not sip.isdeleted(dialog):
            dialog.close()


def test_incomplete_report_cannot_be_exported_and_failure_is_redacted(qapp):
    entered = Event()
    release = Event()
    exports = []

    def runner(*, should_cancel, on_result):
        entered.set()
        assert release.wait(3)
        raise RuntimeError("token=private C:/Users/Example/private.json")

    dialog = DiagnosticsDialog(
        [],
        bundle_builder=lambda **kwargs: exports.append("build"),
        bundle_writer=lambda **kwargs: exports.append("write"),
        save_path_provider=lambda *_args: exports.append("choose"),
    )
    try:
        dialog.start_checks(runner)
        _wait(qapp, entered.is_set)
        assert not dialog.copy_support_bundle()
        assert not dialog.save_support_bundle()
        assert exports == []
        release.set()
        _wait(qapp, lambda: not dialog._checks_pending)
        assert not dialog._results_ready
        assert not dialog.copy_button.isEnabled()
        assert not dialog.save_button.isEnabled()
        assert "incomplete" in dialog.report_view.toPlainText()
        assert "failed" in dialog.action_status.text().lower()
        assert "private" not in dialog.action_status.text()
        assert "private" not in dialog.report_view.toPlainText()
    finally:
        release.set()
        dialog.close()
        dialog._check_thread.join(3)
