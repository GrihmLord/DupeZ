"""Deterministic Qt tests for diagnostics support-bundle actions."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QLabel

from app.core.diagnostics import CheckResult, CheckStatus
from app.core.support_bundle import SupportBundleResult
from app.gui.diagnostics_dialog import DiagnosticsDialog


class _Clipboard:
    def __init__(self, text: str = "") -> None:
        self.value = text

    def setText(self, value: str) -> None:
        self.value = value

    def text(self) -> str:
        return self.value


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture
def results() -> list[CheckResult]:
    return [
        CheckResult(
            name="Network",
            status=CheckStatus.WARN,
            message="target 192.168.1.55 uses aa:bb:cc:dd:ee:ff via [fe80::5%adapter-label]",
            fix_hint="review https://example.test/private?token=value",
        )
    ]


def test_enter_in_report_never_exports_but_focused_copy_still_works(qapp, results):
    clipboard = _Clipboard("keep this value")
    dialog = DiagnosticsDialog(
        results, clipboard=clipboard, bundle_builder=lambda **_: {"status": "sample"},
        save_path_provider=lambda *_: pytest.fail("Unexpected save"),
    )
    try:
        dialog.show()
        dialog.activateWindow()
        qapp.processEvents()
        dialog.report_view.setFocus()
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QTest.keyClick(dialog.report_view, key)
            assert clipboard.text() == "keep this value"
            assert dialog.isVisible()
        dialog.copy_button.setFocus()
        QTest.keyClick(dialog.copy_button, Qt.Key.Key_Return)
        assert json.loads(clipboard.text())["status"] == "sample"
    finally:
        dialog.close()


def test_find_in_redacted_report_wraps_and_escape_returns_to_reading(qapp, results):
    clipboard = _Clipboard("unchanged")
    rows = results + [CheckResult("Network summary", CheckStatus.PASS, "All clear")]
    dialog = DiagnosticsDialog(rows, clipboard=clipboard, bundle_builder=lambda **_: {})
    try:
        dialog.resize(620, 480)
        dialog.show()
        dialog.activateWindow()
        qapp.processEvents()
        view = dialog.report_view
        view.setFocus()
        QTest.keyClick(view, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        field = dialog.find_input
        assert field.hasFocus()
        field.setText("192.168.1.55")
        assert dialog.find_count.text() == "No matches"
        assert not dialog.find_next.isEnabled()
        field.setText("network")
        first = view.textCursor().selectionStart()
        assert view.textCursor().selectedText() == "Network"
        assert dialog.find_count.text() == "1 of 2"
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert dialog.find_count.text() == "2 of 2"
        assert view.textCursor().selectionStart() > first
        QTest.keyClick(field, Qt.Key.Key_F3)
        assert view.textCursor().selectionStart() == first
        QTest.keyClick(field, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
        assert dialog.find_count.text() == "2 of 2"
        dialog.find_previous.click()
        assert dialog.find_count.text() == "1 of 2"
        field.setText("[WARN]")
        assert view.textCursor().selectedText() == "[WARN]"
        assert clipboard.text() == "unchanged"
        QTest.keyClick(field, Qt.Key.Key_Escape)
        assert field.text() == "" and dialog.isVisible() and view.hasFocus()
        assert not view.textCursor().hasSelection()
        QTest.keyClick(view, Qt.Key.Key_Escape)
        assert not dialog.isVisible()
    finally:
        dialog.close()


@pytest.mark.parametrize("work_area", [
    QRect(-800, 40, 800, 560),
    QRect(0, 0, 600, 460),
    QRect(20, 50, 1440, 900),
])
def test_dialog_fits_available_space_including_its_window_frame(qapp, results, monkeypatch, work_area):
    dialog = DiagnosticsDialog(results)
    try:
        screen = SimpleNamespace(availableGeometry=lambda: work_area)
        monkeypatch.setattr(dialog, "screen", lambda: screen)
        # Simulate a 32 px title bar and an 8 px border on the other sides.
        monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
        dialog.run_again_button.show()
        dialog.show()
        dialog.find_input.setText("network")
        qapp.processEvents()
        available = work_area.size() - QSize(16, 40)
        assert dialog.minimumSize() == QSize(360, 400).boundedTo(available)
        assert dialog.size() == QSize(860, 680).boundedTo(available)
        assert dialog.frameGeometry().size().boundedTo(work_area.size()) == dialog.frameGeometry().size()
        assert dialog.rect().contains(dialog.close_button.geometry())
        assert dialog.report_view.height() > 0
    finally:
        dialog.close()


@pytest.mark.parametrize("width,height", [(400, 520), (360, 400), (400, 380)])
def test_narrow_report_controls_fit_and_restore(qapp, results, monkeypatch, width, height):
    dialog = DiagnosticsDialog(results * 3, clipboard=_Clipboard())
    try:
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, width, height))
        monkeypatch.setattr(dialog, "screen", lambda: screen)
        monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
        dialog.run_again_button.show()
        dialog.action_status.setText("Checks finished. Review the results before sharing a report.")
        dialog.show()
        dialog.activateWindow()
        qapp.processEvents()
        field = dialog.find_input
        field.setFocus()
        origin = field.mapTo(dialog, QPoint())
        title = dialog.findChild(QLabel, "dialog_title")
        actions = [dialog.run_again_button, dialog.copy_button, dialog.save_button, dialog.close_button]
        for query in ("absent", "network"):
            field.setText(query)
            qapp.processEvents()
            assert dialog.size() == QSize(width - 16, height - 40)
            assert field.mapTo(dialog, QPoint()) == origin
            assert dialog.report_view.viewport().height() >= 3 * dialog.report_view.fontMetrics().height()
            occupied = []
            for widget in [title, field, dialog.find_count, dialog.find_previous, dialog.find_next, *actions]:
                rect = QRect(widget.mapTo(dialog, QPoint()), widget.size())
                assert dialog.rect().contains(rect)
                assert not any(rect.intersects(other) for other in occupied)
                occupied.append(rect)
                if widget is not field:
                    assert widget.width() >= widget.sizeHint().width()
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert dialog.find_count.text() == "2 of 3"
        dialog.resize(760, 550)
        qapp.processEvents()
        assert field.hasFocus()
        assert dialog.find_count.text() == "2 of 3"
        assert dialog.find_previous.text() == "Previous"
        assert dialog.copy_button.text() == "&Copy Bundle"
        assert dialog.save_button.text() == "&Save Bundle…"
        assert field.mapTo(dialog, QPoint()).y() < title.geometry().bottom()
    finally:
        dialog.close()


@pytest.mark.parametrize("width", [620, 860])
def test_find_stays_in_place_as_match_controls_appear(qapp, results, width):
    dialog = DiagnosticsDialog(results)
    try:
        dialog.show()
        dialog.resize(width, 480)
        qapp.processEvents()
        field = dialog.find_input
        origin = field.mapTo(dialog, QPoint())
        for query in ("no result here", "network", "[", ""):
            field.setText(query)
            qapp.processEvents()
            assert field.mapTo(dialog, QPoint()) == origin
            assert dialog.width() == width
            assert dialog.find_count.isVisible() == bool(query)
            assert dialog.find_next.isVisible() == bool(query)
    finally:
        dialog.close()


@pytest.mark.parametrize("width,height", [(320, 270), (304, 200), (304, 230), (560, 240), (780, 290)])
def test_short_work_area_preserves_search_and_report(qapp, monkeypatch, width, height):
    rows = [CheckResult("Sample", CheckStatus.PASS, "Match " * 10)] * 125
    clipboard = _Clipboard("unchanged")
    dialog = DiagnosticsDialog(
        rows, clipboard=clipboard, bundle_builder=lambda **_: {},
        bundle_writer=lambda **_: pytest.fail("Unexpected export"),
        save_path_provider=lambda *_: pytest.fail("Unexpected save"),
    )
    try:
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, width, height))
        monkeypatch.setattr(dialog, "screen", lambda: screen)
        monkeypatch.setattr(dialog, "frameGeometry", dialog.geometry)
        dialog.run_again_button.show()
        dialog.show()
        dialog.activateWindow()
        field = dialog.find_input
        field.setFocus()
        field.setText("Match")
        dialog.find_previous.click()
        feedback = "Save failed. No support bundle was confirmed. Choose a new filename and check folder permissions."
        dialog.action_status.setText(feedback)
        for _ in range(3):
            qapp.processEvents()
        assert dialog.size() == QSize(width, height)
        assert dialog.find_count.text() == "1250 of 1250"
        assert dialog.action_status.accessibleDescription() == feedback
        view = dialog.report_view
        assert view.viewport().height() >= 2 * view.fontMetrics().height()
        assert view.viewport().rect().intersects(view.cursorRect())
        bounds = []
        for control in (
            field, dialog.find_count, dialog.find_previous, dialog.find_next, view, dialog.run_again_button,
            dialog.copy_button, dialog.save_button, dialog.close_button, dialog.report_heading,
            dialog.findChild(QLabel, "dialog_subtitle"), dialog.action_status,
        ):
            rect = QRect(control.mapTo(dialog, QPoint()), control.size())
            assert dialog.rect().contains(rect)
            assert not any(other.intersects(rect) for other in bounds)
            bounds.append(rect)
            if isinstance(control, QLabel) and control.wordWrap():
                assert control.height() >= control.heightForWidth(control.width())
            elif control is not view:
                assert control.height() >= control.sizeHint().height()
                assert control.width() >= control.minimumSizeHint().width()
        dialog.resize(780, 550)
        qapp.processEvents()
        assert dialog.findChild(QLabel, "dialog_title").isVisible()
        assert dialog.action_status.text() == feedback
        assert field.hasFocus()
        assert dialog.find_count.text() == "1250 of 1250"
        assert clipboard.text() == "unchanged"
    finally:
        dialog.close()


def test_smallest_report_fits_two_lines_inside_the_document_margins(layout_qapp, monkeypatch):
    from app.themes.theme_manager import ThemeManager

    # Rainbow draws a second border pixel on each side of the controls.
    original = layout_qapp.styleSheet()
    manager = ThemeManager()
    layout_qapp.setStyleSheet(manager.create_rainbow_stylesheet(manager.generate_rainbow_colors()))
    rows = [
        CheckResult("Sample", status, "Example text " * 6)
        for status in (CheckStatus.PASS, CheckStatus.WARN, CheckStatus.FAIL)
    ]
    dialog = DiagnosticsDialog(rows, clipboard=_Clipboard())
    try:
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 320, 240))
        monkeypatch.setattr(dialog, "screen", lambda: screen)
        monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
        dialog.show()
        dialog.find_input.setText("Example")
        dialog.action_status.setText("Sample output " + "Example" * 28 + ".json")
        for width, height in ((320, 270), (304, 200), (780, 530), (304, 200)):
            dialog.resize(width, height)
            for _ in range(4):
                layout_qapp.processEvents()
            view = dialog.report_view
            assert dialog.size() == QSize(width, height)
            assert view.viewport().height() >= 2 * (view.fontMetrics().height() + view.document().documentMargin())
            assert dialog.find_input.isVisible()
            assert dialog.find_count.text() == "1 of 18"
            assert dialog.findChild(QLabel, "dialog_title").isVisible() == (height >= 330)
    finally:
        dialog.close()
        dialog.deleteLater()
        layout_qapp.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
        layout_qapp.setStyleSheet(original)


def test_long_action_text_is_recoverable_when_compact(layout_qapp, results):
    dialog = DiagnosticsDialog(
        results, clipboard=_Clipboard(), bundle_builder=lambda **_: {},
        bundle_writer=lambda **_: pytest.fail("Unexpected export"),
        save_path_provider=lambda *_: pytest.fail("Unexpected save"),
    )
    try:
        dialog.resize(360, 400)
        dialog.show()
        label = dialog.action_status
        message = "Saved the redacted support bundle as " + "W" * 45 + ".json."
        label.setText(message)
        layout_qapp.processEvents()
        assert label.text() != message
        assert label.text().endswith(".json.")
        assert label.accessibleDescription() == message
        assert label.toolTip()
        dialog.resize(980, 600)
        layout_qapp.processEvents()
        assert label.text() == message
        assert not label.toolTip()
        label.setText("Save canceled.")
        assert label.accessibleDescription() == "Save canceled."
    finally:
        dialog.close()


def test_find_keeps_visible_match_in_view_across_resizes_without_undoing_scroll(qapp):
    rows = [
        CheckResult("Marker" if i % 20 == 0 else f"Item {i}", CheckStatus.PASS, "Sample note " * 16)
        for i in range(50)
    ]
    clipboard = _Clipboard("unchanged")
    dialog = DiagnosticsDialog(
        rows, clipboard=clipboard, bundle_builder=lambda **_: {},
        save_path_provider=lambda *_: pytest.fail("Unexpected save"),
    )
    try:
        dialog.show()
        dialog.activateWindow()
        dialog.resize(860, 680)
        qapp.processEvents()
        view = dialog.report_view
        dialog.find_input.setText("marker")
        dialog.find_next.setFocus()
        QTest.keyClick(dialog.find_next, Qt.Key.Key_Return)
        qapp.processEvents()
        start = view.textCursor().selectionStart()
        assert view.viewport().rect().contains(view.cursorRect())
        for width, height in [(360, 400), (620, 480), (620, 400)]:
            dialog.resize(width, height)
            qapp.processEvents()
            assert dialog.find_next.hasFocus()
            assert dialog.find_count.text() == "2 of 3"
            assert view.textCursor().selectionStart() == start
            assert view.textCursor().selectedText() == "Marker"
            assert view.viewport().rect().contains(view.cursorRect())

        view.verticalScrollBar().setValue(0)
        dialog.resize(420, 450)
        qapp.processEvents()
        assert view.verticalScrollBar().value() == 0
        QTest.keyClick(dialog.find_next, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
        assert dialog.find_count.text() == "1 of 3"
        assert view.viewport().rect().contains(view.cursorRect())
        assert clipboard.text() == "unchanged"
    finally:
        dialog.close()


def test_find_keeps_selected_match_and_scroll_during_progress(qapp):
    rows = [CheckResult(f"Item {index}", CheckStatus.PASS, "📄 Ready") for index in range(50)]
    dialog = DiagnosticsDialog(rows)
    try:
        dialog.show()
        dialog.find_input.setText("ready")
        for _ in range(20):
            dialog.find_next.click()
        view = dialog.report_view
        position = view.verticalScrollBar().value()
        assert position > 0
        assert view.textCursor().selectedText() == "Ready"
        start = view.textCursor().selectionStart()
        dialog._check_messages.put(("progress", rows[-1]))
        dialog._poll_checks()
        assert dialog.find_count.text() == "21 of 51"
        assert view.verticalScrollBar().value() == position
        assert view.textCursor().selectionStart() == start
        assert view.textCursor().selectedText() == "Ready"
    finally:
        dialog.close()


def test_find_handles_live_results_revisions_and_dialog_reuse(qapp):
    rows = [CheckResult("Saved window", CheckStatus.PASS, "Preferences restored")]
    dialog = DiagnosticsDialog([])
    try:
        dialog.show()
        dialog.find_input.setText("window")
        for i in range(2):
            dialog._check_messages.put(("progress", rows[0]))
            dialog._poll_checks()
            assert dialog.find_count.text() == f"1 of {i + 1}"
            assert dialog.report_view.textCursor().selectedText() == "window"
        dialog._check_messages.put(("complete", [CheckResult("New result", CheckStatus.PASS, "OK")]))
        dialog._poll_checks()
        assert dialog.find_count.text() == "No matches"
        dialog.close()
        assert not dialog.find_input.text()
        assert not dialog.find_input.isUndoAvailable()
    finally:
        dialog.close()


def test_dialog_actions_are_accessible_and_report_is_redacted(
    qapp: QApplication,
    results: list[CheckResult],
) -> None:
    dialog = DiagnosticsDialog(
        results,
        bundle_builder=lambda **_kwargs: {},
        bundle_writer=lambda **_kwargs: SupportBundleResult({}),
        default_save_path="C:/safe/support-bundle.json",
    )
    try:
        report = dialog.report_view.toPlainText()

        assert dialog.report_view.isReadOnly() is True
        assert dialog.report_view.accessibleName() == "Diagnostic check results"
        assert dialog.copy_button.accessibleName() == (
            "Copy redacted support bundle"
        )
        assert dialog.save_button.accessibleName() == (
            "Save redacted support bundle"
        )
        assert "192.168.1.55" not in report
        assert "192.168.1.x" in report
        assert "aa:bb:cc:dd:ee:ff" not in report
        assert "fe80::5" not in report
        assert "adapter-label" not in report
        assert "[IPv6-redacted]" in report
        assert "token=value" not in report
    finally:
        dialog.close()


def test_copy_uses_redacted_data_light_bundle_and_reports_success(
    qapp: QApplication,
    results: list[CheckResult],
) -> None:
    clipboard = _Clipboard()
    received = {}

    def build_bundle(**kwargs):
        received.update(kwargs)
        return {
            "schema": "dupez.support_bundle.v1",
            "message": (
                "target 192.168.1.55 aa:bb:cc:dd:ee:ff "
                "https://[2001:db8::5]:8443/private?token=value"
            ),
            "counts": {"192.0.2.31": 2, "total": 2},
        }

    dialog = DiagnosticsDialog(
        results,
        bundle_builder=build_bundle,
        clipboard=clipboard,
        default_save_path="C:/safe/support-bundle.json",
    )
    try:
        dialog.copy_button.click()
        qapp.processEvents()
        copied = clipboard.text()

        assert received["include_account_data"] is False
        assert received["include_file_list"] is False
        assert received["diagnostic_results"] == results
        copied_data = json.loads(copied)
        assert copied_data["schema"] == "dupez.support_bundle.v1"
        assert copied_data["counts"] == {"total": 2}
        assert "192.168.1.55" not in copied
        assert "aa:bb:cc:dd:ee:ff" not in copied
        assert "2001:db8::5" not in copied
        assert "https://ipv6-redacted.invalid:8443/[REDACTED]" in copied
        assert "token=value" not in copied
        assert "Copied" in dialog.action_status.text()
    finally:
        dialog.close()


def test_copy_failure_does_not_replace_clipboard_or_expose_error(
    qapp: QApplication,
    results: list[CheckResult],
) -> None:
    clipboard = _Clipboard("keep me")
    dialog = DiagnosticsDialog(
        results,
        bundle_builder=lambda **_kwargs: (_ for _ in ()).throw(
            RuntimeError(r"token=private C:\Users\Example\secret")
        ),
        clipboard=clipboard,
        default_save_path="C:/safe/support-bundle.json",
    )
    try:
        assert dialog.copy_support_bundle() is False

        feedback = dialog.action_status.text()
        assert clipboard.text() == "keep me"
        assert "failed" in feedback.lower()
        assert "private" not in feedback
        assert "Example" not in feedback
    finally:
        dialog.close()


def test_copy_and_save_export_the_same_redacted_check_details(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("DUPEZ_USER_ROOT", str(tmp_path / "profile"))
    monkeypatch.setenv("DUPEZ_FORCE_USER_DATA", "1")
    clipboard = _Clipboard()
    requested = tmp_path / "review.json"
    result = CheckResult(
        "Résumé", CheckStatus.WARN, 'details {"access_token": "sample value"}',
        fix_hint="Review 192.0.2.42", fix_command="view https://example.org/private-details",
    )
    dialog = DiagnosticsDialog(
        [result], clipboard=clipboard, default_save_path=requested,
        save_path_provider=lambda _parent, initial: initial,
    )
    try:
        assert dialog.copy_support_bundle()
        assert dialog.save_support_bundle()
        copied = json.loads(clipboard.text())
        saved = json.loads(requested.read_text(encoding="utf-8"))
        assert copied["diagnostics"] == saved["diagnostics"]
        assert saved["diagnostics"]["results"] == [{
            "name": "Résumé",
            "status": "warn",
            "message": 'details {"access_token": "[REDACTED]"}',
            "fix_hint": "Review 192.0.2.x",
            "fix_command": "view https://example.org/[REDACTED]",
        }]
        for payload in (copied, saved):
            assert payload["privacy_inventory"]["include_account_data"] is False
            assert payload["privacy_inventory"]["items"] == []
    finally:
        dialog.close()


def test_copy_leaves_clipboard_untouched_if_redaction_removes_every_field(qapp, results):
    clipboard = _Clipboard("keep me")
    dialog = DiagnosticsDialog(
        results, bundle_builder=lambda **_kwargs: {"192.0.2.31": 2}, clipboard=clipboard,
    )
    try:
        assert dialog.copy_support_bundle() is False
        assert clipboard.text() == "keep me"
        assert "failed" in dialog.action_status.text().lower()
    finally:
        dialog.close()


@pytest.mark.parametrize("payload", [["unexpected"], {"value": float("nan")}, {"value": float("inf")}])
def test_invalid_report_preserves_existing_clipboard(qapp, results, payload):
    clipboard = _Clipboard("keep me")
    dialog = DiagnosticsDialog(results, bundle_builder=lambda **_kwargs: payload, clipboard=clipboard)
    try:
        assert not dialog.copy_support_bundle()
        assert clipboard.text() == "keep me"
        assert "failed" in dialog.action_status.text().lower()
    finally:
        dialog.close()


def test_copy_reports_uncertainty_if_clipboard_read_back_fails(
    qapp: QApplication,
    results: list[CheckResult],
) -> None:
    class WriteOnlyClipboard(_Clipboard):
        def text(self) -> str:
            raise OSError("clipboard read failed")

    clipboard = WriteOnlyClipboard()
    dialog = DiagnosticsDialog(
        results, bundle_builder=lambda **_kwargs: {"sample": True}, clipboard=clipboard,
    )
    try:
        assert dialog.copy_support_bundle() is False
        assert json.loads(clipboard.value) == {"sample": True}
        assert dialog.action_status.text() == (
            "Could not verify the clipboard contents. Try copying again."
        )
    finally:
        dialog.close()


def test_save_picker_does_not_offer_to_overwrite_a_bundle(
    qapp: QApplication,
    results: list[CheckResult],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    requested = tmp_path / "existing.json"
    requested.write_text('{"keep": true}', encoding="utf-8")
    selected = {}

    def choose_file(_parent, _caption, _initial, _filter, *, options):
        selected["options"] = options
        return str(requested), _filter

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_file)
    monkeypatch.setenv("DUPEZ_USER_ROOT", str(tmp_path / "profile"))
    monkeypatch.setenv("DUPEZ_FORCE_USER_DATA", "1")
    dialog = DiagnosticsDialog(results, default_save_path=requested)
    try:
        assert dialog.save_support_bundle() is False
        assert selected["options"] & QFileDialog.Option.DontConfirmOverwrite
        assert requested.read_text(encoding="utf-8") == '{"keep": true}'
        assert dialog.action_status.text() == (
            "A file with that name already exists. Choose a different filename."
        )
    finally:
        dialog.close()


def test_save_uses_safe_default_and_verifies_created_file(
    qapp: QApplication,
    results: list[CheckResult],
    tmp_path: Path,
) -> None:
    requested = tmp_path / "saved-support.json"
    default_path = tmp_path / "support-bundle-20260824T123456Z.json"
    received = {}

    def choose_path(_parent, initial: str) -> str:
        received["initial"] = initial
        return str(requested)

    def write_bundle(**kwargs) -> SupportBundleResult:
        received.update(kwargs)
        path = Path(kwargs["output_path"])
        path.write_text("{}", encoding="utf-8")
        return SupportBundleResult(payload={}, path=path)

    dialog = DiagnosticsDialog(
        results,
        bundle_writer=write_bundle,
        save_path_provider=choose_path,
        default_save_path=default_path,
    )
    try:
        assert dialog.save_support_bundle() is True

        assert received["initial"] == str(default_path)
        assert received["output_path"] == str(requested)
        assert received["include_account_data"] is False
        assert received["include_file_list"] is False
        assert received["diagnostic_results"] == results
        assert requested.is_file()
        assert "saved-support.json" in dialog.action_status.text()
        assert str(tmp_path) not in dialog.action_status.text()
    finally:
        dialog.close()


def test_save_cancel_and_failure_feedback_are_honest_and_redacted(
    qapp: QApplication,
    results: list[CheckResult],
    tmp_path: Path,
) -> None:
    writes = []
    canceled = DiagnosticsDialog(
        results,
        bundle_writer=lambda **kwargs: writes.append(kwargs),
        save_path_provider=lambda _parent, _initial: "",
        default_save_path=tmp_path / "default.json",
    )
    try:
        assert canceled.save_support_bundle() is False
        assert writes == []
        assert "canceled" in canceled.action_status.text().lower()
    finally:
        canceled.close()

    failed = DiagnosticsDialog(
        results,
        bundle_writer=lambda **_kwargs: (_ for _ in ()).throw(
            PermissionError(r"C:\Users\Example\token=private")
        ),
        save_path_provider=lambda _parent, _initial: str(tmp_path / "out.json"),
        default_save_path=tmp_path / "default.json",
    )
    try:
        assert failed.save_support_bundle() is False
        feedback = failed.action_status.text()
        assert "failed" in feedback.lower()
        assert "Example" not in feedback
        assert "private" not in feedback
    finally:
        failed.close()


def test_dashboard_opens_the_diagnostics_dialog(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.core import diagnostics
    from app.gui import diagnostics_dialog
    from app.gui.dashboard import DupeZDashboard

    opened = {}
    constructed = []

    class _Dialog:
        def __init__(self, received, parent) -> None:
            constructed.append(self)
            opened["results"] = received
            opened["parent"] = parent

        def exec(self) -> None:
            opened["executed"] = True

        def isVisible(self) -> bool:
            return False

        def start_checks(self, runner) -> None:
            opened["runner"] = runner

    def run_checks():
        raise AssertionError("The dashboard must not execute checks on the UI thread")

    monkeypatch.setattr(diagnostics, "run_all_checks", run_checks)
    monkeypatch.setattr(diagnostics_dialog, "DiagnosticsDialog", _Dialog)
    parent = SimpleNamespace()

    DupeZDashboard._show_diagnostics(parent)
    DupeZDashboard._show_diagnostics(parent)

    assert opened == {
        "results": [],
        "parent": parent,
        "runner": run_checks,
        "executed": True,
    }
    assert isinstance(parent._diagnostics_dialog, _Dialog)
    assert constructed == [parent._diagnostics_dialog]


def test_dashboard_reuses_visible_diagnostics_without_starting_checks() -> None:
    from types import SimpleNamespace

    from app.gui.dashboard import DupeZDashboard

    calls = []
    dialog = SimpleNamespace(
        isVisible=lambda: True,
        raise_=lambda: calls.append("raise"),
        activateWindow=lambda: calls.append("activate"),
    )
    DupeZDashboard._show_diagnostics(SimpleNamespace(_diagnostics_dialog=dialog))
    assert calls == ["raise", "activate"]
