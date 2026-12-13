"""Deterministic Qt tests for diagnostics support-bundle actions."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QFileDialog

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
