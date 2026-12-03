"""Dry-run startup checks use inert service, discovery, and keyboard doubles."""

import ast
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.core.controller import AppController
from app.core.safety_policy import SafetyPolicy, is_safety_dry_run
from app.gui import dashboard
from app.gui.panels import gpc_panel, lan_cut_panel


def controller(dry_run):
    return SimpleNamespace(
        safety_policy=SafetyPolicy(dry_run=dry_run),
        state=SimpleNamespace(settings=SimpleNamespace(safety_dry_run=not dry_run)),
    )


@pytest.mark.parametrize("dry_run", [False, True])
def test_active_policy_takes_precedence_over_saved_settings(dry_run):
    assert is_safety_dry_run(controller(dry_run)) is dry_run


def test_legacy_controller_fixture_without_policy_is_not_dry_run():
    assert not is_safety_dry_run(SimpleNamespace())
    assert not is_safety_dry_run(None)


def test_controller_discovery_returns_before_network_or_thread_access():
    inert = controller(True)
    assert AppController.scan_devices(inert) == []
    assert AppController.start_auto_scan(inert) is None


@pytest.mark.parametrize("dry_run", [False, True])
def test_lan_initial_scan_is_not_scheduled_in_dry_run(monkeypatch, dry_run):
    schedule = Mock()
    monkeypatch.setattr(lan_cut_panel.QTimer, "singleShot", schedule)
    panel = SimpleNamespace(_view=SimpleNamespace(controller=controller(dry_run)), _start_scan=Mock())
    lan_cut_panel.LanCutPanel._schedule_initial_scan(panel)
    assert schedule.call_count == int(not dry_run)
    panel._start_scan.assert_not_called()


def test_lan_delayed_scan_rechecks_active_policy_before_ui_or_worker_access():
    panel = SimpleNamespace(_view=SimpleNamespace(controller=controller(True)))
    lan_cut_panel.LanCutPanel._start_scan(panel)


@pytest.mark.parametrize("dry_run", [False, True])
def test_gpc_discovery_and_monitor_do_not_start_in_dry_run(monkeypatch, dry_run):
    monitor = Mock()
    factory = Mock(return_value=monitor)
    worker = Mock()
    thread = Mock(return_value=worker)
    scan = Mock(return_value=[])
    monkeypatch.setattr(gpc_panel, "DeviceMonitor", factory)
    monkeypatch.setattr(gpc_panel.threading, "Thread", thread)
    monkeypatch.setattr(gpc_panel, "scan_devices", scan)
    panel = SimpleNamespace(
        _view=SimpleNamespace(controller=controller(dry_run), _invoke_main=Mock()),
        _on_device_connect=Mock(), _on_device_disconnect=Mock(),
    )
    gpc_panel.GPCPanel._start_device_discovery(panel)
    assert factory.call_count == int(not dry_run)
    assert monitor.start.call_count == int(not dry_run)
    assert thread.call_count == int(not dry_run)
    assert worker.start.call_count == int(not dry_run)
    scan.assert_not_called()


@pytest.mark.parametrize("dry_run", [False, True])
def test_tray_hook_registration_uses_active_policy(monkeypatch, dry_run):
    listener = Mock()
    manager = SimpleNamespace(add_listener=Mock(return_value=listener))
    monkeypatch.setattr(dashboard, "hotkey_manager", manager)
    monkeypatch.setattr(dashboard, "KEYBOARD_AVAILABLE", True)
    monkeypatch.setenv("QT_QPA_PLATFORM", "fixture")
    window = SimpleNamespace(
        controller=controller(dry_run), _minimize_to_tray=True,
        _hotkey_toggle_visibility=Mock(),
    )
    dashboard.DupeZDashboard._setup_tray_hotkey(window)
    assert manager.add_listener.call_count == int(not dry_run)
    assert listener.start.call_count == int(not dry_run)


def test_dry_run_hotkey_rebind_does_not_register_or_discard_emergency_cleanup(monkeypatch):
    owner = Mock()
    manager = Mock()
    monkeypatch.setattr(dashboard, "hotkey_manager", manager)
    window = SimpleNamespace(
        controller=controller(True), _hotkeys_closing=False,
        _disruption_hotkeys=owner, _sync_panic_shortcut=Mock(),
    )
    dashboard.DupeZDashboard._apply_disruption_hotkeys(window)
    owner.configure.assert_not_called()
    owner.cancel_pending_starts.assert_called_once_with()
    owner.close.assert_not_called()
    manager.remove_listener.assert_called_once_with("tray_toggle")
    window._sync_panic_shortcut.assert_called_once_with()


@pytest.mark.parametrize("method", [
    "_hotkey_toggle_visibility", "_toggle_visibility_slot", "_check_for_updates",
])
def test_dry_run_queued_callbacks_return_before_native_or_updater_access(method):
    window = SimpleNamespace(controller=controller(True))
    getattr(dashboard.DupeZDashboard, method)(window)


def test_dry_run_direct_global_start_never_calls_selected_target_action():
    action = Mock()
    window = SimpleNamespace(
        controller=controller(True), clumsy_view=SimpleNamespace(_on_disrupt=action),
        statusBar=Mock(return_value=Mock()),
    )
    dashboard.DupeZDashboard._start_disruption_hotkey(window)
    action.assert_not_called()


@pytest.mark.parametrize("dry_run", [False, True])
def test_actual_main_network_startup_blocks_are_inert_in_dry_run(dry_run):
    # Execute the actual guarded startup statements with inert imports, without
    # constructing the application, a window, or any network service.
    path = Path(__file__).resolve().parents[1] / "app" / "main.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
    blocks = [node for node in ast.walk(main) if isinstance(node, ast.If)
              and isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not)
              and isinstance(node.test.operand, ast.Name) and node.test.operand.id == "dry_run"]
    assert len(blocks) == 3
    start_monitor = Mock()
    resolve_webhook = Mock(return_value=SimpleNamespace(kind="generic", url="https://example.invalid", rate_limit_per_min=1))
    register_sink = Mock()
    overlay = SimpleNamespace(start=Mock(return_value=True), base_url="http://127.0.0.1")
    modules = {
        "app.core.patch_monitor": SimpleNamespace(start_background_monitoring=start_monitor),
        "app.core.data_persistence": SimpleNamespace(settings_manager=SimpleNamespace(get_setting=Mock(return_value=True))),
        "app.core.audit_webhook_config": SimpleNamespace(resolve_audit_webhook=resolve_webhook),
        "app.core.audit_webhook": SimpleNamespace(DiscordWebhookSink=Mock(), GenericWebhookSink=Mock(), register_sink=register_sink),
    }
    imports = []

    def inert_import(name, *_args, **_kwargs):
        imports.append(name)
        return modules[name]

    namespace = {
        "__builtins__": {"__import__": inert_import, "Exception": Exception},
        "dry_run": dry_run, "window": SimpleNamespace(overlay_server_owner=overlay),
        "log_info": Mock(), "log_warning": Mock(),
    }
    exec(compile(ast.Module(body=blocks, type_ignores=[]), str(path), "exec"), namespace)
    assert bool(imports) is (not dry_run)
    for action in (start_monitor, resolve_webhook, register_sink, overlay.start):
        assert action.call_count == int(not dry_run)
