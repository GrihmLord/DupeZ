"""Accessible diagnostics dialog and redacted support-bundle actions."""

from __future__ import annotations

import json
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from typing import Any, Callable, Iterable

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.diagnostics import CheckStatus
from app.core.support_bundle import (
    SupportBundleResult,
    build_support_bundle,
    default_support_bundle_path,
    sanitize_support_value,
    write_support_bundle,
)
from app.logs.logger import log_error, log_info

__all__ = ["DiagnosticsDialog", "format_diagnostics_report"]

_DIAGNOSTICS_STYLE = """
DiagnosticsDialog { font-size: 13px; }
QLabel#dialog_title { font-size: 24px; font-weight: 600; }
QLabel#dialog_subtitle { font-size: 13px; }
QLabel#report_heading { font-weight: 600; padding-top: 4px; }
QPlainTextEdit { padding: 14px; border-radius: 3px; font-family: 'JetBrains Mono', Consolas, monospace; font-size: 13px; }
QPushButton { padding: 9px 16px; min-height: 20px; border-radius: 3px; font-size: 13px; }
"""


def _safe_text(value: Any) -> str:
    sanitized = sanitize_support_value(str(value or ""))
    return sanitized if isinstance(sanitized, str) else ""


def format_diagnostics_report(results: Iterable[Any]) -> str:
    """Format diagnostic results after applying support-bundle redaction."""
    entries = list(results)
    icons = {
        CheckStatus.PASS: "[OK]  ",
        CheckStatus.WARN: "[WARN]",
        CheckStatus.FAIL: "[FAIL]",
    }
    failures = sum(
        1 for result in entries if result.status == CheckStatus.FAIL
    )
    lines = [
        f"{len(entries)} checks — {failures} failing",
        "=" * 40,
        "",
    ]
    for result in entries:
        lines.append(
            f"{icons.get(result.status, '[?]')} {_safe_text(result.name)}"
        )
        lines.append(f"        {_safe_text(result.message)}")
        if result.fix_hint:
            lines.append(f"        fix: {_safe_text(result.fix_hint)}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _run_checks(
    runner: Callable[..., Iterable[Any]],
    messages: Queue,
    cancelled: Event,
) -> None:
    """The worker owns no Qt objects and never updates a deleted dialog."""
    def report(result: Any) -> None:
        if not cancelled.is_set():
            messages.put(("progress", result))

    try:
        results = list(runner(should_cancel=cancelled.is_set, on_result=report))
        if not cancelled.is_set():
            messages.put(("complete", results))
    except Exception as exc:
        if not cancelled.is_set():
            messages.put(("error", type(exc).__name__))


class DiagnosticsDialog(QDialog):
    """Show checks and export only the redacted support-bundle payload."""

    def __init__(
        self,
        results: Iterable[Any],
        parent: QWidget | None = None,
        *,
        bundle_builder: Callable[..., dict[str, Any]] = build_support_bundle,
        bundle_writer: Callable[..., SupportBundleResult] = write_support_bundle,
        save_path_provider: Callable[[QWidget, str], str] | None = None,
        default_save_path: Path | str | None = None,
        clipboard: Any = None,
    ) -> None:
        super().__init__(parent)
        self._results = list(results)
        self._bundle_builder = bundle_builder
        self._bundle_writer = bundle_writer
        self._save_path_provider = save_path_provider or self._choose_save_path
        self._default_save_path = default_save_path
        self._clipboard = clipboard
        self._results_ready = True
        self._checks_pending = False
        self._closed = False
        self._check_thread: Thread | None = None
        self._check_cancelled = Event()
        self._check_messages: Queue = Queue()
        self._pending_runner: Callable[..., Iterable[Any]] | None = None
        self._check_timer = QTimer(self)
        self._check_timer.setInterval(40)
        self._check_timer.timeout.connect(self._poll_checks)
        # Capture only the event: a running worker must not retain the widget.
        self.destroyed.connect(lambda _obj=None, event=self._check_cancelled: event.set())

        self.setWindowTitle("DupeZ Diagnostics")
        self.setModal(True)
        self.resize(860, 680)
        self.setMinimumSize(620, 480)
        self.setAccessibleName("DupeZ Diagnostics")
        self.setStyleSheet(_DIAGNOSTICS_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)
        title = QLabel("Diagnostics")
        title.setObjectName("dialog_title")
        layout.addWidget(title)
        intro = QLabel(
            "Review local checks below. Copy and Save create a redacted JSON "
            "support bundle; account data and file listings are omitted."
        )
        intro.setWordWrap(True)
        intro.setObjectName("dialog_subtitle")
        intro.setProperty("role", "muted")
        intro.setAccessibleName("Support bundle privacy notice")
        layout.addWidget(intro)

        report_heading = QLabel("Local check results")
        report_heading.setObjectName("report_heading")
        layout.addWidget(report_heading)
        self.report_view = QPlainTextEdit()
        self.report_view.setReadOnly(True)
        self.report_view.setTabChangesFocus(True)
        report_heading.setBuddy(self.report_view)
        self.report_view.setPlainText(format_diagnostics_report(self._results))
        self.report_view.setAccessibleName("Diagnostic check results")
        self.report_view.setAccessibleDescription(
            "Read-only, redacted results from local diagnostic checks"
        )
        layout.addWidget(self.report_view, 1)

        self.action_status = QLabel("No support bundle action has run yet.")
        self.action_status.setWordWrap(True)
        self.action_status.setTextFormat(Qt.TextFormat.PlainText)
        self.action_status.setAccessibleName("Support bundle action status")
        self.action_status.setProperty("role", "status")
        layout.addWidget(self.action_status)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.copy_button = QPushButton("&Copy Bundle")
        self.copy_button.setAccessibleName("Copy redacted support bundle")
        self.copy_button.setToolTip(
            "Copy redacted support bundle JSON to the clipboard"
        )
        self.copy_button.clicked.connect(self.copy_support_bundle)
        buttons.addWidget(self.copy_button)

        self.save_button = QPushButton("&Save Bundle…")
        self.save_button.setProperty("role", "primary")
        self.save_button.setAccessibleName("Save redacted support bundle")
        self.save_button.setToolTip("Save a redacted JSON support bundle")
        self.save_button.clicked.connect(self.save_support_bundle)
        buttons.addWidget(self.save_button)

        buttons.addStretch()
        self.close_button = QPushButton("Cl&ose")
        self.close_button.setAccessibleName("Close diagnostics")
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        QWidget.setTabOrder(self.report_view, self.copy_button)
        QWidget.setTabOrder(self.copy_button, self.save_button)
        QWidget.setTabOrder(self.save_button, self.close_button)

    def start_checks(self, runner: Callable[..., Iterable[Any]]) -> bool:
        """Start one owned run; wait for a cancelled check before reopening."""
        if self._checks_pending and not self._closed:
            return False
        self._closed = False
        self._checks_pending = True
        self._results = []
        self._set_results_ready(False)
        self._set_action_tone("")
        self.action_status.setText("Checks are running. Close to cancel remaining checks.")
        if self._check_thread is not None and self._check_thread.is_alive():
            self._check_cancelled.set()
            self._pending_runner = runner
            self.report_view.setPlainText("Finishing the previous check before restarting…")
        else:
            self._begin_checks(runner)
        self._check_timer.start()
        return True

    def _begin_checks(self, runner: Callable[..., Iterable[Any]]) -> None:
        self._pending_runner = None
        self._check_cancelled.clear()
        self._check_messages = Queue()
        self.report_view.setPlainText("Running local checks…")
        self._check_thread = Thread(
            target=_run_checks,
            args=(runner, self._check_messages, self._check_cancelled),
            name="DupeZ-diagnostics",
            daemon=True,
        )
        try:
            self._check_thread.start()
        except Exception as exc:
            self._check_thread = None
            self._check_messages.put(("error", type(exc).__name__))

    def _poll_checks(self) -> None:
        if self._closed:
            return
        if self._pending_runner is not None:
            if self._check_thread is not None and self._check_thread.is_alive():
                return
            self._begin_checks(self._pending_runner)
        while True:
            try:
                kind, value = self._check_messages.get_nowait()
            except Empty:
                return
            if kind == "progress":
                self._results.append(value)
                self.report_view.setPlainText(
                    format_diagnostics_report(self._results)
                    + "\n\nRunning remaining local checks…"
                )
                continue
            self._check_timer.stop()
            self._checks_pending = False
            if kind == "complete":
                self._results = value
                self.report_view.setPlainText(format_diagnostics_report(value))
                self._set_results_ready(True)
                self.action_status.setText("Checks finished. Review their results before exporting.")
            else:
                log_error(f"Diagnostics worker failed ({value})")
                self.report_view.setPlainText(
                    format_diagnostics_report(self._results)
                    + "\n\nChecks failed to finish; these results are incomplete."
                )
                self._set_action_status(
                    "Checks failed to finish. Close and reopen diagnostics to retry.",
                    success=False,
                )
            return

    def _set_results_ready(self, ready: bool) -> None:
        self._results_ready = ready
        self.copy_button.setEnabled(ready)
        self.save_button.setEnabled(ready)

    def _cancel_checks(self) -> None:
        self._closed = True
        self._check_cancelled.set()
        self._pending_runner = None
        self._check_timer.stop()
        if self._checks_pending:
            self._checks_pending = False
            self._set_results_ready(False)
            self.action_status.setText("Checks canceled; no complete report is available.")

    def done(self, result: int) -> None:
        self._cancel_checks()
        super().done(result)

    def closeEvent(self, event) -> None:
        self._cancel_checks()
        super().closeEvent(event)

    @staticmethod
    def _choose_save_path(parent: QWidget, initial_path: str) -> str:
        selected, _filter = QFileDialog.getSaveFileName(
            parent,
            "Save Redacted Support Bundle",
            initial_path,
            "JSON files (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        return selected

    def _set_action_status(self, message: str, *, success: bool) -> None:
        self.action_status.setText(message)
        self._set_action_tone("success" if success else "error")

    def _set_action_tone(self, tone: str) -> None:
        """Let the active theme render status without overriding its palette."""
        self.action_status.setProperty("status", tone)
        self.action_status.style().unpolish(self.action_status)
        self.action_status.style().polish(self.action_status)

    def _bundle_kwargs(self) -> dict[str, Any]:
        return {
            "include_account_data": False,
            "include_file_list": False,
            "diagnostic_results": self._results,
        }

    def copy_support_bundle(self) -> bool:
        """Build, re-sanitize, and copy JSON without exposing raw failures."""
        if not self._results_ready:
            return False
        failure_message = "Copy failed. Try again."
        try:
            payload = self._bundle_builder(**self._bundle_kwargs())
            safe_payload = sanitize_support_value(payload)
            if not isinstance(safe_payload, dict):
                raise TypeError("support bundle payload must be an object")
            if not safe_payload:
                raise ValueError("Support bundle contains no exportable fields after redaction")
            rendered = json.dumps(
                safe_payload,
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
            )
            clipboard = self._clipboard or QApplication.clipboard()
            failure_message = "Could not verify the clipboard contents. Try copying again."
            clipboard.setText(rendered)
            read_text = getattr(clipboard, "text", None)
            if callable(read_text) and read_text() != rendered:
                raise OSError("clipboard did not retain support bundle text")
        except Exception as exc:
            log_error(
                "Support bundle copy failed "
                f"({type(exc).__name__})"
            )
            self._set_action_status(
                failure_message,
                success=False,
            )
            return False

        log_info("Redacted support bundle copied to clipboard")
        self._set_action_status(
            "Copied the redacted support bundle JSON to the clipboard.",
            success=True,
        )
        return True

    def save_support_bundle(self) -> bool:
        """Prompt for an exclusive JSON destination and verify the result."""
        if not self._results_ready:
            return False
        try:
            initial = self._default_save_path or default_support_bundle_path()
            selected = self._save_path_provider(self, str(initial))
        except Exception as exc:
            log_error(
                "Support bundle destination selection failed "
                f"({type(exc).__name__})"
            )
            self._set_action_status(
                "Save failed before a destination could be selected.",
                success=False,
            )
            return False

        if not selected:
            self._set_action_tone("")
            self.action_status.setText("Save canceled; no file was written.")
            return False

        try:
            result = self._bundle_writer(
                output_path=selected,
                **self._bundle_kwargs(),
            )
            saved_path = Path(result.path) if result.path is not None else None
            if saved_path is None or not saved_path.is_file():
                raise OSError("support bundle writer did not create a file")
        except FileExistsError:
            self._set_action_status(
                "A file with that name already exists. Choose a different filename.",
                success=False,
            )
            return False
        except Exception as exc:
            log_error(
                "Support bundle save failed "
                f"({type(exc).__name__})"
            )
            self._set_action_status(
                "Save failed. No support bundle was confirmed; choose a new "
                "JSON filename and check folder permissions.",
                success=False,
            )
            return False

        log_info("Redacted support bundle saved")
        safe_name = _safe_text(saved_path.name) or "the selected JSON file"
        self._set_action_status(
            f"Saved the redacted support bundle as {safe_name}.",
            success=True,
        )
        return True
