"""Accessible diagnostics dialog and redacted support-bundle actions."""

from __future__ import annotations

from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from typing import Any, Callable, Iterable

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer
from PyQt6.QtGui import QKeyEvent, QKeySequence, QShortcut, QTextCursor, QTextDocumentFragment
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
    prepare_support_bundle,
    sanitize_support_value,
    write_support_bundle,
)
from app.gui.window_placement import fit_dialog_to_screen
from app.logs.logger import log_error, log_info

__all__ = ["DiagnosticsDialog", "format_diagnostics_report"]

_DIAGNOSTICS_STYLE = """
DiagnosticsDialog { font-size: 13px; }
QLabel#dialog_title { font-size: 24px; font-weight: 600; }
QLabel#dialog_subtitle { font-size: 13px; }
QLabel#report_heading { font-weight: 600; padding-top: 4px; }
QLineEdit#report_find { padding: 6px 9px; min-height: 20px; border-radius: 3px; }
QPushButton[role="find"] { padding: 5px 9px; min-height: 20px; }
QPlainTextEdit { padding: 14px; border-radius: 3px; font-family: 'JetBrains Mono', Consolas, monospace; font-size: 13px; }
QPushButton { padding: 9px 16px; min-height: 20px; border-radius: 3px; font-size: 13px; }
"""


def _safe_text(value: Any) -> str:
    sanitized = sanitize_support_value(str(value or ""))
    return sanitized if isinstance(sanitized, str) else ""


def _check_summary(entries: list[Any]) -> str:
    passed = sum(result.status == CheckStatus.PASS for result in entries)
    warnings = sum(result.status == CheckStatus.WARN for result in entries)
    failed = sum(result.status == CheckStatus.FAIL for result in entries)
    warning_label = "warning" if warnings == 1 else "warnings"
    return f"{passed} passed  ·  {warnings} {warning_label}  ·  {failed} failed"


def format_diagnostics_report(results: Iterable[Any], *, include_summary: bool = True) -> str:
    """Format diagnostic results after applying support-bundle redaction."""
    entries = list(results)
    icons = {
        CheckStatus.PASS: "[OK]  ",
        CheckStatus.WARN: "[WARN]",
        CheckStatus.FAIL: "[FAIL]",
    }
    lines = [_check_summary(entries), "=" * 40, ""] if include_summary else []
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


class _ReportStatus(QLabel):
    """Keep the full plain-text feedback available even for long filenames."""

    def __init__(self, message: str) -> None:
        super().__init__()
        self._line_limit = 3
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(message)

    def setText(self, message: str) -> None:  # noqa: N802
        self.setAccessibleDescription(message)
        self._fit_text()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_text()

    def set_line_limit(self, lines: int) -> None:
        if lines != self._line_limit:
            self._line_limit = lines
            self._fit_text()

    def _fit_text(self) -> None:
        message = self.accessibleDescription()
        metrics = self.fontMetrics()
        rect = self.contentsRect()
        bounds = metrics.boundingRect(rect, Qt.TextFlag.TextWordWrap, message)
        if bounds.width() > rect.width() or bounds.height() > metrics.height() * self._line_limit:
            super().setText(metrics.elidedText(message, Qt.TextElideMode.ElideMiddle, rect.width()))
            self.setToolTip(QTextDocumentFragment.fromPlainText(message).toHtml())
        else:
            super().setText(message)
            self.setToolTip("")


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
        self._runner: Callable[..., Iterable[Any]] | None = None
        self._check_timer = QTimer(self)
        self._check_timer.setInterval(40)
        self._check_timer.timeout.connect(self._poll_checks)
        # Capture only the event: a running worker must not retain the widget.
        self.destroyed.connect(lambda _obj=None, event=self._check_cancelled: event.set())

        self.setWindowTitle("DupeZ Diagnostics")
        self.setModal(True)
        self.resize(860, 680)
        self.setAccessibleName("DupeZ Diagnostics")
        self.setStyleSheet(_DIAGNOSTICS_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)
        self._add_heading_and_search(layout)
        intro = QLabel("Redacted JSON excludes account data and file lists.")
        intro.setWordWrap(True)
        intro.setObjectName("dialog_subtitle")
        intro.setProperty("role", "muted")
        intro.setAccessibleName("Support bundle privacy notice")
        layout.addWidget(intro)

        self.report_heading = QLabel()
        self.report_heading.setObjectName("report_heading")
        self.report_heading.setWordWrap(True)
        layout.addWidget(self.report_heading)
        self.report_view = QPlainTextEdit()
        self.report_view.setReadOnly(True)
        self.report_view.setTabChangesFocus(True)
        # Coalesce reflows and discard any outstanding reveal with the report.
        self._reveal_match = QTimer(self.report_view)
        self._reveal_match.setSingleShot(True)
        self._reveal_match.timeout.connect(self.report_view.ensureCursorVisible)
        self.report_view.installEventFilter(self)
        self.report_heading.setBuddy(self.report_view)
        self._show_results(0)
        self.report_view.setAccessibleName("Diagnostic check results")
        self.report_view.setAccessibleDescription(
            "Read-only, redacted results from local diagnostic checks"
        )
        layout.addWidget(self.report_view, 1)

        self.action_status = _ReportStatus("Review the results before sharing a report.")
        self.action_status.setAccessibleName("Support bundle action status")
        self.action_status.setProperty("role", "status")
        layout.addWidget(self.action_status)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.run_again_button = QPushButton("&Run Again")
        self.run_again_button.setAccessibleName("Run local checks again")
        self.run_again_button.setToolTip("Replace these results with a fresh set of checks")
        self.run_again_button.clicked.connect(self._run_again)
        self.run_again_button.hide()
        buttons.addWidget(self.run_again_button)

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
        self._actions = buttons
        self._compact = False
        self._short = False
        # Qt can otherwise turn Enter in the read-only report into a clipboard write.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.report_view.setFocus()
        QWidget.setTabOrder(self.report_view, self.run_again_button)
        QWidget.setTabOrder(self.run_again_button, self.copy_button)
        QWidget.setTabOrder(self.copy_button, self.save_button)
        QWidget.setTabOrder(self.save_button, self.close_button)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        fit_dialog_to_screen(self, QSize(360, 400))

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: N802
        # Check before the report rewraps so readers who scrolled away keep their place.
        if event.type() == QEvent.Type.Resize and watched is self.report_view and self._matches:
            cursor = watched.textCursor()
            if (
                (cursor.selectionStart(), cursor.selectionEnd()) == self._matches[self._match_index]
                and watched.viewport().rect().intersects(watched.cursorRect())
            ):
                self._reveal_match.start(0)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        compact = self.width() < 700
        short = self.height() < 330
        self.action_status.set_line_limit(1 if self.height() < 230 else 3)
        if (compact, short) == (self._compact, self._short):
            return
        self._compact = compact
        self._short = short
        # Keep the same controls and tab order when moving between displays.
        if short:
            margins, spacing, padding, report = (6, 4, 6, 4), 2, "4px 5px", "2px"
        elif compact:
            margins, spacing, padding, report = (8, 10, 8, 10), 6, "9px 5px", "6px"
        else:
            margins, spacing, padding, report = (24, 22, 24, 22), 16, "", ""
        self.layout().setContentsMargins(*margins)
        self.layout().setSpacing(spacing)
        # The native title bar still identifies this dialog on short displays.
        self._title.setVisible(not short)
        self._header.setSpacing(0 if short else 8)
        # Leave room for the report's document margins even with 2 px theme borders.
        self.report_heading.setStyleSheet("padding-top: 0px;" if short else "")
        self._search_bar.setStyleSheet(
            "QLineEdit#report_find, QPushButton[role='find'] { padding: 3px 8px; }" if short else ""
        )
        self._header.setDirection(
            QHBoxLayout.Direction.TopToBottom if compact or short else QHBoxLayout.Direction.LeftToRight
        )
        self._search_bar.setMaximumWidth(560 if compact or short else 440)
        self._search_bar.layout().setSpacing(4 if compact else 8)
        self.find_input.setMinimumWidth(60 if compact else 130)
        self.find_previous.setText("▲" if compact else "Previous")
        self.find_next.setText("▼" if compact else "Next")
        self.report_view.setStyleSheet(f"padding: {report};" if report else "")
        # QPlainTextEdit's default minimum reserves more space than the scrollable text needs.
        self.report_view.setMinimumHeight(32 if short else 0)
        self._actions.setSpacing(6 if compact else 10)
        self.run_again_button.setText("&Run" if compact else "&Run Again")
        self.copy_button.setText("&Copy" if compact else "&Copy Bundle")
        self.save_button.setText("&Save…" if compact else "&Save Bundle…")
        for button in (self.run_again_button, self.copy_button, self.save_button, self.close_button):
            button.setStyleSheet(f"padding: {padding};" if padding else "")

    def _add_heading_and_search(self, layout: QVBoxLayout) -> None:
        header = QHBoxLayout()
        self._header = header
        header.setSpacing(8)
        title = QLabel("Diagnostics")
        self._title = title
        title.setObjectName("dialog_title")
        header.addWidget(title)
        header.addStretch()
        # Keep the typing position still when the match controls appear.
        search = QWidget()
        self._search_bar = search
        search.setMaximumWidth(440)
        header.addWidget(search, 1)
        controls = QHBoxLayout(search)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        self.find_input = QLineEdit()
        self.find_input.setObjectName("report_find")
        self.find_input.setAccessibleName("Find in redacted report")
        self.find_input.setPlaceholderText("Find in report (Ctrl+F)")
        self.find_input.setToolTip("Enter or F3 for next match, Shift+F3 for previous, Esc to clear")
        self.find_input.setClearButtonEnabled(True)
        self.find_input.setMinimumWidth(130)
        controls.addWidget(self.find_input, 1)
        self.find_count = QLabel()
        self.find_count.setAccessibleName("Report search matches")
        self.find_count.hide()
        controls.addWidget(self.find_count)
        self.find_previous = QPushButton("Previous")
        self.find_next = QPushButton("Next")
        for button, hint in (
            (self.find_previous, "Previous match (Shift+F3)"),
            (self.find_next, "Next match (F3)"),
        ):
            button.setAccessibleName(hint)
            button.setToolTip(hint)
            button.setProperty("role", "find")
            button.hide()
            controls.addWidget(button)
        layout.addLayout(header)
        self._matches: list[tuple[int, int]] = []
        self._match_index = 0
        self.find_input.textChanged.connect(lambda: self._refresh_matches(reset=True))
        self.find_previous.clicked.connect(lambda: self._move_match(-1))
        self.find_next.clicked.connect(lambda: self._move_match(1))
        QShortcut(QKeySequence.StandardKey.Find, self, self._focus_find)
        QShortcut(QKeySequence("F3"), self, lambda: self._move_match(1))
        QShortcut(QKeySequence("Shift+F3"), self, lambda: self._move_match(-1))

    def _focus_find(self) -> None:
        self.find_input.setFocus()
        self.find_input.selectAll()

    def _refresh_matches(self, *, reset: bool) -> None:
        """Search only the displayed text. Keep the reader's place as checks arrive."""
        query = self.find_input.text()
        if reset:
            self._matches.clear()
            self._match_index = 0
        start = self._matches[-1][1] if self._matches else 0
        if query:
            document = self.report_view.document()
            cursor = document.find(query, start)
            while not cursor.isNull():
                self._matches.append((cursor.selectionStart(), cursor.selectionEnd()))
                cursor = document.find(query, cursor.selectionEnd())
        self.find_count.setVisible(bool(query))
        for button in (self.find_previous, self.find_next):
            button.setVisible(bool(query))
            button.setEnabled(len(self._matches) > 1)
        if self._matches:
            self._move_match(0, select=not start)
        else:
            self.find_count.setText("No matches" if query else "")
            if reset:
                cursor = self.report_view.textCursor()
                cursor.clearSelection()
                self.report_view.setTextCursor(cursor)

    def _move_match(self, step: int, *, select: bool = True) -> None:
        if not self._matches:
            self._focus_find()
            return
        self._match_index = (self._match_index + step) % len(self._matches)
        self.find_count.setText(f"{self._match_index + 1} of {len(self._matches)}")
        if select:
            start, end = self._matches[self._match_index]
            cursor = self.report_view.textCursor()
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            self.report_view.setTextCursor(cursor)
            self.report_view.ensureCursorVisible()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and (self.find_input.hasFocus() or self.find_input.text()):
            self.find_input.setText("")
            self.report_view.setFocus()
            return
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            focused = self.focusWidget()
            if isinstance(focused, QPushButton):
                if not event.isAutoRepeat():
                    focused.click()
            elif self.find_input.text():
                self._move_match(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            return
        super().keyPressEvent(event)

    def _show_results(self, shown: int, *, incomplete: bool = False) -> None:
        """Append one batch without interrupting selection or scrolling."""
        self.report_heading.setText(_check_summary(self._results))
        text = format_diagnostics_report(self._results[shown:], include_summary=False)
        if incomplete:
            text = (text + "\n\nChecks stopped early. These results are incomplete.").strip()
        if not shown:
            self.report_view.setPlainText(text or "No results available.")
        elif text:
            scrollbar = self.report_view.verticalScrollBar()
            position = scrollbar.value()
            self.report_view.appendPlainText("\n" + text)
            scrollbar.setValue(position)
        if self.find_input.text():
            self._refresh_matches(reset=not shown)

    def _run_again(self) -> None:
        if self._runner is not None:
            self.start_checks(self._runner)

    def start_checks(self, runner: Callable[..., Iterable[Any]]) -> bool:
        """Start one owned run; wait for a cancelled check before reopening."""
        if self._checks_pending and not self._closed:
            return False
        self._closed = False
        self._checks_pending = True
        self._runner = runner
        self._results = []
        self.find_input.setText("")
        self.run_again_button.show()
        self.run_again_button.setEnabled(False)
        self.report_heading.setText("Local check results")
        self._set_results_ready(False)
        self._set_action_tone("")
        self.action_status.setText("Checks are running. Close to cancel remaining checks.")
        if self._check_thread is not None and self._check_thread.is_alive():
            self._check_cancelled.set()
            self.report_view.setPlainText("Finishing the previous check before restarting…")
        else:
            self._begin_checks(runner)
        self._check_timer.start()
        return True

    def _begin_checks(self, runner: Callable[..., Iterable[Any]]) -> None:
        self._check_cancelled.clear()
        self._check_messages = Queue()
        self.report_view.setPlainText("Running local checks…")
        if self.find_input.text():
            self._refresh_matches(reset=True)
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
        if self._check_cancelled.is_set() and self._runner is not None:
            if self._check_thread is not None and self._check_thread.is_alive():
                return
            self._begin_checks(self._runner)
        shown = len(self._results)
        while True:
            try:
                kind, value = self._check_messages.get_nowait()
            except Empty:
                if len(self._results) > shown:
                    self._show_results(shown)
                return
            if kind != "progress":
                break
            self._results.append(value)

        self._check_timer.stop()
        self._checks_pending = False
        self.run_again_button.setEnabled(True)
        if kind == "complete":
            # The worker's final list may revise results already shown.
            if value[:shown] != self._results[:shown]:
                shown = 0
            self._results = value
            self._show_results(shown)
            self._set_results_ready(True)
            self.action_status.setText("Checks finished. Review the results before sharing a report.")
        else:
            log_error(f"Diagnostics worker failed ({value})")
            self._show_results(shown, incomplete=True)
            self._set_action_status(
                "Checks failed to finish. Try running them again.",
                success=False,
            )

    def _set_results_ready(self, ready: bool) -> None:
        self._results_ready = ready
        self.copy_button.setEnabled(ready)
        self.save_button.setEnabled(ready)

    def _cancel_checks(self) -> None:
        self.find_input.setText("")
        self._closed = True
        self._check_cancelled.set()
        self._runner = None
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
        self._set_action_tone("ready" if success else "danger")

    def _set_action_tone(self, tone: str) -> None:
        """Let the active theme render status without overriding its palette."""
        self.action_status.setProperty("uiState", tone)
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
            _, rendered = prepare_support_bundle(payload, ensure_ascii=False)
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
