"""Native entry-point regression controls; no DLL, driver or packet execution."""
from contextlib import contextmanager
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.core import safe_subprocess
from app.firewall import native_divert_engine as native


@pytest.fixture
def boundary(monkeypatch, tmp_path):
    state = SimpleNamespace(held=False, entries=[], last_error=0)
    path = tmp_path / "WinDivert.dll"
    api = MagicMock()

    @contextmanager
    def guard(requested):
        state.entries.append(requested)
        state.held = True
        try:
            yield path
        finally:
            state.held = False
            state.last_error = 999  # Win32 cleanup may alter thread error state.

    def load(*args, **kwargs):
        assert state.held
        assert args == (str(path),)
        assert kwargs == {"use_last_error": True, "winmode": 0x800}
        return api

    loader = MagicMock(side_effect=load)
    monkeypatch.setattr(native, "locked_managed_windivert", guard)
    monkeypatch.setattr(native.ctypes, "WinDLL", loader, raising=False)
    monkeypatch.setattr(native.ctypes, "get_last_error", lambda: state.last_error, raising=False)
    monkeypatch.setattr(native.ctypes, "set_last_error", lambda value: setattr(state, "last_error", value), raising=False)
    monkeypatch.setattr(native, "log_info", lambda *_: None)
    monkeypatch.setattr(native, "log_error", lambda *_: None)
    monkeypatch.setattr(native, "log_warning", lambda *_: None)
    monkeypatch.setattr(native, "_TRAFFIC_ANALYZER_AVAILABLE", False)
    return state, path, api, loader


def test_constructor_loads_validated_absolute_path_with_system_only_dependencies(boundary):
    state, path, api, loader = boundary
    wrapper = native.WinDivertDLL("caller-supplied-path")
    assert state.entries == ["caller-supplied-path"]
    assert wrapper._dll_path == path
    assert wrapper._dll is api
    loader.assert_called_once()
    assert not state.held


def test_direct_constructor_rejects_guard_failure_before_loading(boundary, monkeypatch):
    _, _, _, loader = boundary

    @contextmanager
    def rejected(_):
        raise ValueError("unreviewed DLL or driver")
        yield  # pragma: no cover

    monkeypatch.setattr(native, "locked_managed_windivert", rejected)
    with pytest.raises(ValueError, match="unreviewed"):
        native.WinDivertDLL("unreviewed")
    loader.assert_not_called()


@pytest.mark.parametrize("handle,error", [(41, 0), (native.INVALID_HANDLE_VALUE, 87)])
def test_open_rechecks_pair_under_lock_and_preserves_native_error(boundary, handle, error):
    state, path, api, _ = boundary
    wrapper = native.WinDivertDLL("requested")

    def open_handle(*args):
        assert state.held
        assert state.entries == ["requested", path]
        assert args == (b"true", native.WINDIVERT_LAYER_NETWORK_FORWARD, -7, 2)
        state.last_error = error
        return handle

    api.WinDivertOpen.side_effect = open_handle
    assert wrapper.open("true", native.WINDIVERT_LAYER_NETWORK_FORWARD, -7, 2) == handle
    assert not state.held
    assert state.last_error == error
    api.WinDivertClose.assert_not_called()


def test_changed_pair_between_constructor_and_open_never_reaches_driver(boundary, monkeypatch):
    _, _, api, _ = boundary
    wrapper = native.WinDivertDLL("requested")

    @contextmanager
    def rejected(_):
        raise ValueError("driver integrity changed")
        yield  # pragma: no cover

    monkeypatch.setattr(native, "locked_managed_windivert", rejected)
    with pytest.raises(ValueError, match="integrity"):
        wrapper.open("true")
    api.WinDivertOpen.assert_not_called()
    api.WinDivertClose.assert_not_called()


@pytest.mark.parametrize("close_fails", [False, True])
def test_post_open_guard_failure_closes_new_owned_handle_and_keeps_original_error(boundary, monkeypatch, close_fails):
    _, path, api, _ = boundary
    wrapper = native.WinDivertDLL("requested")
    api.WinDivertOpen.return_value = 41
    if close_fails:
        api.WinDivertClose.side_effect = OSError("close failed")

    @contextmanager
    def post_failure(_):
        yield path
        raise ValueError("post-open integrity fault")

    monkeypatch.setattr(native, "locked_managed_windivert", post_failure)
    with pytest.raises(ValueError, match="post-open integrity fault"):
        wrapper.open("true")
    api.WinDivertClose.assert_called_once_with(41)


def test_post_open_guard_failure_does_not_close_invalid_handle(boundary, monkeypatch):
    _, path, api, _ = boundary
    wrapper = native.WinDivertDLL("requested")
    api.WinDivertOpen.return_value = native.INVALID_HANDLE_VALUE

    @contextmanager
    def post_failure(_):
        yield path
        raise ValueError("post-open integrity fault")

    monkeypatch.setattr(native, "locked_managed_windivert", post_failure)
    with pytest.raises(ValueError, match="integrity fault"):
        wrapper.open("true")
    api.WinDivertClose.assert_not_called()


@pytest.mark.parametrize("reject", [False, True])
def test_engine_start_preserves_environment_and_unrelated_processes(boundary, monkeypatch, reject):
    _, _, api, loader = boundary
    original_environment = dict(os.environ)
    process_run = MagicMock(side_effect=AssertionError("must not terminate external processes"))
    set_directory = MagicMock(side_effect=AssertionError("must not change global DLL search"))
    monkeypatch.setattr(safe_subprocess, "run", process_run)
    monkeypatch.setattr(native.ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(SetDllDirectoryW=set_directory)), raising=False)
    threads = MagicMock()
    threads.return_value.is_alive.return_value = False
    monkeypatch.setattr(native.threading, "Thread", threads)
    api.WinDivertOpen.return_value = 41
    engine = native.NativeWinDivertEngine("requested", "true", [], {})
    engine.params["a2s_enabled"] = False
    monkeypatch.setattr(engine, "_init_modules", lambda: None)
    if reject:
        @contextmanager
        def rejected(_):
            raise ValueError("managed files rejected")
            yield  # pragma: no cover
        monkeypatch.setattr(native, "locked_managed_windivert", rejected)
    assert engine.start() is (not reject)
    assert dict(os.environ) == original_environment
    process_run.assert_not_called()
    set_directory.assert_not_called()
    if reject:
        loader.assert_not_called()
        threads.assert_not_called()
        assert not engine.alive
    else:
        assert threads.call_count == 2
        assert engine._handle == 41
        engine.stop()
        api.WinDivertClose.assert_called_once_with(41)
