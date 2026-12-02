"""Tests for app.core.diagnostics (v5.7.0 feature #8)."""

from __future__ import annotations

from app.core.diagnostics import (
    ALL_CHECKS,
    CheckResult,
    CheckStatus,
    run_all_checks,
    run_check,
)


class TestRegistry:
    """ALL_CHECKS structure + lookup contract."""

    def test_registry_non_empty(self) -> None:
        # At least the 8 documented checks should be registered.
        assert len(ALL_CHECKS) >= 8

    def test_every_check_has_unique_name(self) -> None:
        names = [c.name for c in ALL_CHECKS]
        assert len(names) == len(set(names)), "duplicate check names"

    def test_documented_checks_present(self) -> None:
        names = {c.name for c in ALL_CHECKS}
        for required in (
            "admin", "windivert", "npcap", "clumsy",
            "wifi_adapter", "update_pubkey", "data_directory", "secret_store",
            "persistence_key", "audit_chain", "firewall", "episode_store",
        ):
            assert required in names, f"missing check: {required}"


class TestRunAllChecks:
    """run_all_checks — returns list, every entry is CheckResult."""

    def test_returns_one_result_per_check(self) -> None:
        results = run_all_checks()
        assert len(results) == len(ALL_CHECKS)

    def test_every_result_is_valid(self) -> None:
        for r in run_all_checks():
            assert isinstance(r, CheckResult)
            assert r.name
            assert r.status in (
                CheckStatus.PASS, CheckStatus.WARN, CheckStatus.FAIL
            )
            assert isinstance(r.message, str)
            assert isinstance(r.fix_hint, str)
            assert isinstance(r.fix_command, str)

    def test_does_not_raise_on_any_check(self) -> None:
        # The whole reason we wrap individual checks in try/except —
        # one failing check must not bring down the whole report.
        run_all_checks()  # must not raise


class TestRunCheck:
    """run_check by name — returns result or None for unknown."""

    def test_known_check_returns_result(self) -> None:
        r = run_check("admin")
        assert r is not None
        assert r.name

    def test_unknown_check_returns_none(self) -> None:
        assert run_check("nonexistent_check_name") is None

    def test_fail_check_includes_fix_hint(self) -> None:
        # If a FAIL check is present in the report, it should also
        # carry a fix_hint — otherwise the wizard can't suggest a fix.
        for r in run_all_checks():
            if r.status == CheckStatus.FAIL:
                assert r.fix_hint, (
                    f"check {r.name!r} is FAIL with no fix_hint — "
                    f"add one or downgrade to WARN"
                )


class TestWifiAdapterDiagnostic:
    """WiFi path troubleshooting output stays specific and private."""

    def test_masks_local_ip_in_message(self, monkeypatch) -> None:
        from app.core import diagnostics
        from app.network import wifi_probe

        monkeypatch.setattr(
            wifi_probe,
            "get_wifi_route_info",
            lambda: wifi_probe.WifiRouteInfo(
                is_wifi=False,
                adapter_name="Ethernet",
                local_ip="192.168.50.123",
                reason="adapter name did not match WiFi indicators",
                psutil_available=True,
            ),
        )

        result = diagnostics._check_wifi_adapter()

        assert result.status == CheckStatus.WARN
        assert "192.168.50.x" in result.message
        assert "192.168.50.123" not in result.message
        assert "passive diagnostic" in result.fix_hint


class TestDefenderDiagnostic:
    """Endpoint-protection diagnostics stay passive and actionable."""

    def test_recent_detection_is_reported_without_paths(self, monkeypatch) -> None:
        from app.core import diagnostics
        from app.core.defender_posture import DefenderPosture

        monkeypatch.setattr(diagnostics.sys, "platform", "win32")
        monkeypatch.setattr(
            "app.core.defender_posture.query_defender_posture",
            lambda: DefenderPosture(
                available=True,
                status="warn",
                message="Microsoft Defender reported 1 recent detection(s)",
                recent_detection_count=1,
                latest_threat_name="PUA:Win32/FalsePositive",
                latest_detection_time="2026-07-01T12:00:00-05:00",
            ),
        )

        result = diagnostics._check_firewall_exclusion()

        assert result.status == CheckStatus.WARN
        assert "PUA:Win32/FalsePositive" in result.message
        assert "Protection History" in result.fix_hint
        assert "exclusions" in result.fix_hint
        assert "Users/ExampleUser" not in result.message


class TestDiagnosticProgress:
    def test_cancellation_discards_current_result_and_skips_remaining(self, monkeypatch):
        from threading import Event

        from app.core import diagnostics

        cancelled = Event()
        completed = CheckResult("first", CheckStatus.PASS, "ready")
        visited = []

        def cancel_during_check():
            visited.append("second")
            cancelled.set()
            return CheckResult("second", CheckStatus.PASS, "must be discarded")

        monkeypatch.setattr(diagnostics, "ALL_CHECKS", [
            diagnostics.DiagnosticCheck("first", "", lambda: completed),
            diagnostics.DiagnosticCheck("second", "", cancel_during_check),
            diagnostics.DiagnosticCheck("third", "", lambda: visited.append("third")),
        ])
        progress = []
        results = diagnostics.run_all_checks(
            should_cancel=cancelled.is_set, on_result=progress.append
        )
        assert results == progress == [completed]
        assert visited == ["second"]

    def test_cancel_before_first_check_does_not_call_runner(self, monkeypatch):
        from app.core import diagnostics

        visited = []
        monkeypatch.setattr(diagnostics, "ALL_CHECKS", [
            diagnostics.DiagnosticCheck("first", "", lambda: visited.append("first")),
        ])
        assert diagnostics.run_all_checks(should_cancel=lambda: True) == []
        assert visited == []

    def test_failed_check_reports_warning_and_continues(self, monkeypatch):
        from app.core import diagnostics

        def broken():
            raise OSError("test check failure")

        completed = CheckResult("second", CheckStatus.PASS, "ready")
        monkeypatch.setattr(diagnostics, "ALL_CHECKS", [
            diagnostics.DiagnosticCheck("first", "", broken),
            diagnostics.DiagnosticCheck("second", "", lambda: completed),
        ])
        progress = []
        results = diagnostics.run_all_checks(on_result=progress.append)
        assert results == progress
        assert results[0].status == CheckStatus.WARN
        assert results[1] == completed


class TestManagedRuntimePresence:
    def test_resources_are_resolved_from_package_not_working_directory(self, monkeypatch, tmp_path):
        from app.core import diagnostics
        from app.utils import helpers

        managed = tmp_path / "installed" / "app"
        firewall = managed / "firewall"
        firewall.mkdir(parents=True)
        for name in ("clumsy.exe", "WinDivert.dll", "WinDivert64.sys"):
            (firewall / name).write_bytes(b"presence-only test fixture")
        working = tmp_path / "unrelated"
        working.mkdir()
        monkeypatch.chdir(working)
        # PyInstaller also supplies __file__ inside its managed extraction tree.
        monkeypatch.setattr(helpers, "__file__", str(managed / "utils" / "helpers.py"))

        clumsy = diagnostics._check_clumsy_fallback()
        windivert = diagnostics._check_windivert_files()
        assert clumsy.status == windivert.status == CheckStatus.PASS
        assert "not exercised" in clumsy.message
        assert "separately" in windivert.message
        assert str(tmp_path) not in clumsy.message

    def test_working_directory_decoys_cannot_satisfy_missing_resources(self, monkeypatch, tmp_path):
        from app.core import diagnostics
        from app.utils import helpers

        decoys = tmp_path / "app" / "firewall"
        decoys.mkdir(parents=True)
        for name in ("clumsy.exe", "WinDivert.dll", "WinDivert64.sys"):
            (decoys / name).write_bytes(b"decoy")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(helpers, "__file__", str(tmp_path / "absent" / "app" / "utils" / "helpers.py"))

        clumsy = diagnostics._check_clumsy_fallback()
        assert clumsy.status == CheckStatus.FAIL
        assert "require" in clumsy.fix_hint
        assert diagnostics._check_windivert_files().status == CheckStatus.FAIL

    def test_named_directories_are_not_runtime_files(self, monkeypatch, tmp_path):
        from app.core import diagnostics
        from app.utils import helpers

        firewall = tmp_path / "app" / "firewall"
        for name in ("clumsy.exe", "WinDivert.dll", "WinDivert64.sys"):
            (firewall / name).mkdir(parents=True)
        monkeypatch.setattr(helpers, "__file__", str(tmp_path / "app" / "utils" / "helpers.py"))
        assert diagnostics._check_clumsy_fallback().status == CheckStatus.FAIL
        assert diagnostics._check_windivert_files().status == CheckStatus.FAIL
