"""Bounded-response behavior for the split helper transport."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import psutil
import pytest

import dupez_helper
from app.firewall_helper import auth, elevation, ipc_client, transport
from app.firewall_helper.ipc_client import DisruptionManagerProxy
from app.firewall_helper.protocol import (
    ERR_BAD_REQUEST,
    ERR_INTERNAL,
    ERR_NOT_READY,
    ERR_TIMEOUT,
    ERR_UNKNOWN_OP,
    OP_DISRUPT_DEVICE,
    OP_PING,
    Request,
    Response,
)

_PRIVATE_ERROR = "private-auth-value C:/private-user/private-helper.exe"


@pytest.fixture
def unavailable_helper(monkeypatch):
    """Exercise startup failure branches without any real IPC or elevation."""
    class _UnavailableClient:
        def __init__(self, **_kwargs) -> None:
            pass

        def connect(self, **_kwargs) -> None:
            raise ConnectionError(_PRIVATE_ERROR)

    discarded = []
    monkeypatch.setattr(ipc_client, "PipeClient", _UnavailableClient)
    monkeypatch.setattr(auth, "generate_token", lambda: b"x" * 32)
    monkeypatch.setattr(
        auth, "discard_token_sentinel", lambda: discarded.append(True) or True
    )
    monkeypatch.setattr(elevation, "ensure_helper_running", lambda **_kwargs: 123)
    monkeypatch.setattr(
        psutil, "Process", lambda _pid: SimpleNamespace(is_running=lambda: True)
    )
    return discarded


def test_initialize_reports_readiness_timeout(
    monkeypatch, unavailable_helper, caplog
) -> None:
    monkeypatch.setattr(ipc_client, "_HELPER_READY_TIMEOUT_SEC", 0.0)
    proxy = DisruptionManagerProxy()

    assert proxy.initialize() is False

    assert "did not become ready within 90 seconds after launch" in (
        proxy.initialization_error
    )
    assert "pending authorization prompt" in proxy.initialization_error
    assert unavailable_helper == [True]
    assert _PRIVATE_ERROR not in caplog.text


def test_initialize_accepts_late_helper_after_one_elevation_attempt(
    monkeypatch, unavailable_helper
) -> None:
    clock = [100.0]
    launches = []
    calls = []

    def _launch(**_kwargs):
        # Time spent in the authorization prompt precedes the ready deadline.
        clock[0] += 120.0
        launches.append(clock[0])
        return 123

    def _advance(seconds):
        clock[0] += seconds

    class _SlowHelperClient:
        def __init__(self, **_kwargs) -> None:
            pass

        def connect(self, **_kwargs) -> None:
            if not launches:
                raise ConnectionError("not launched")
            if clock[0] - launches[0] < 40.0:
                clock[0] += 5.0
                raise ConnectionError("still starting")

        def call(self, request, **_kwargs):
            calls.append(request.op)
            return Response.success(request.request_id, True)

    monkeypatch.setattr(ipc_client, "PipeClient", _SlowHelperClient)
    monkeypatch.setattr(elevation, "ensure_helper_running", _launch)
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", _advance)
    proxy = DisruptionManagerProxy()

    assert ipc_client._HELPER_READY_TIMEOUT_SEC == 90.0
    assert proxy.initialize() is True

    assert len(launches) == 1
    assert 40.0 <= clock[0] - launches[0] < 45.0
    assert calls == [OP_PING, ipc_client.OP_INITIALIZE]
    assert proxy.initialization_error == ""
    assert unavailable_helper == []


@pytest.mark.parametrize(
    ("error_type", "expected"),
    [
        (elevation.ElevationError, "authorization was refused"),
        (RuntimeError, "could not be launched"),
    ],
)
def test_initialize_reports_safe_elevation_failure(
    monkeypatch, unavailable_helper, caplog, error_type, expected
) -> None:
    def _fail(**_kwargs):
        raise error_type(_PRIVATE_ERROR)

    monkeypatch.setattr(elevation, "ensure_helper_running", _fail)
    proxy = DisruptionManagerProxy()

    assert proxy.initialize() is False

    assert expected in proxy.initialization_error
    assert _PRIVATE_ERROR not in proxy.initialization_error
    assert _PRIVATE_ERROR not in caplog.text
    assert proxy._helper_spawn_attempted is True


def test_initialize_reports_early_helper_exit(
    monkeypatch, unavailable_helper, caplog
) -> None:
    monkeypatch.setattr(
        psutil, "Process", lambda _pid: SimpleNamespace(is_running=lambda: False)
    )
    proxy = DisruptionManagerProxy()

    assert proxy.initialize() is False

    assert "exited before becoming ready" in proxy.initialization_error
    assert unavailable_helper == [True]
    assert _PRIVATE_ERROR not in caplog.text


@pytest.mark.parametrize(
    ("error_code", "expected"),
    [
        (ERR_BAD_REQUEST, "rejected the initialization request"),
        (ERR_UNKNOWN_OP, "does not support the initialization request"),
        (ERR_INTERNAL, "initialization failed"),
        (ERR_NOT_READY, "is not ready to initialize"),
        (ERR_TIMEOUT, "reported an initialization timeout"),
        (999, "initialization failed"),
    ],
)
def test_initialize_maps_protocol_failure_without_copying_payload(
    monkeypatch, caplog, error_code, expected
) -> None:
    proxy = DisruptionManagerProxy()
    monkeypatch.setattr(
        proxy,
        "_call",
        lambda _op: Response.failure(1, error_code, _PRIVATE_ERROR),
    )

    assert proxy.initialize() is False

    assert expected in proxy.initialization_error
    assert _PRIVATE_ERROR not in proxy.initialization_error
    assert _PRIVATE_ERROR not in caplog.text


def test_initialize_clears_previous_error_before_retry_and_after_success(
    monkeypatch,
) -> None:
    proxy = DisruptionManagerProxy()
    assert proxy.initialization_error == ""
    monkeypatch.setattr(proxy, "_call", lambda _op: Response.success(1, False))

    assert proxy.initialize() is False
    assert "could not initialize the disruption engine" in proxy.initialization_error

    def _succeed(_op):
        assert proxy.initialization_error == ""
        return Response.success(2, True)

    monkeypatch.setattr(proxy, "_call", _succeed)
    assert proxy.initialize() is True
    assert proxy.initialization_error == ""


@pytest.mark.parametrize(
    ("error_type", "expected"),
    [
        (TimeoutError, "timed out while initializing"),
        (ConnectionError, "Connection to the privileged helper was lost"),
        (OSError, "Connection to the privileged helper was lost"),
    ],
)
def test_initialize_reports_transport_failure_and_keeps_payload_private(
    caplog, error_type, expected
) -> None:
    closed = []

    class _FailingClient:
        def call(self, _request, *, timeout_ms):
            assert timeout_ms == transport.MUTATION_TIMEOUT_MS
            raise error_type(_PRIVATE_ERROR)

        def close(self):
            closed.append(True)

    proxy = DisruptionManagerProxy()
    proxy._client = _FailingClient()
    proxy._connected = True

    assert proxy.initialize() is False

    assert expected in proxy.initialization_error
    assert _PRIVATE_ERROR not in proxy.initialization_error
    assert _PRIVATE_ERROR not in caplog.text
    assert closed == [True]
    assert proxy._client is None
    assert proxy._connected is False


def test_initialize_does_not_classify_arbitrary_exception_text(
    monkeypatch, caplog
) -> None:
    def _fail(_op):
        raise RuntimeError("helper exited before becoming ready " + _PRIVATE_ERROR)

    proxy = DisruptionManagerProxy()
    monkeypatch.setattr(proxy, "_call", _fail)

    assert proxy.initialize() is False

    assert proxy.initialization_error == ipc_client._INITIALIZATION_FAILED
    assert _PRIVATE_ERROR not in caplog.text
    assert "exited before becoming ready" not in caplog.text


def test_factor_prompt_deadline_precedes_helper_readiness_deadline() -> None:
    assert dupez_helper._HELPER_FACTOR_PROMPT_TIMEOUT_MS > 0
    assert (
        dupez_helper._HELPER_FACTOR_PROMPT_TIMEOUT_MS / 1000.0
        < ipc_client._HELPER_READY_TIMEOUT_SEC
    )


def test_early_helper_exit_discards_pending_sentinel(
    monkeypatch,
) -> None:
    class _UnavailableClient:
        def __init__(self, **_kwargs) -> None:
            pass

        def connect(self, **_kwargs) -> None:
            raise ConnectionError("unavailable")

    discarded: list[bool] = []
    monkeypatch.setattr(ipc_client, "PipeClient", _UnavailableClient)
    monkeypatch.setattr(
        elevation,
        "ensure_helper_running",
        lambda **_kwargs: 2_147_483_000,
    )
    monkeypatch.setattr(
        auth,
        "discard_token_sentinel",
        lambda: discarded.append(True) or True,
    )
    proxy = DisruptionManagerProxy()

    with pytest.raises(RuntimeError, match="exited before becoming ready"):
        proxy._ensure_helper()

    assert discarded == [True]


class _Win32File:
    def __init__(self, closed: threading.Event) -> None:
        self.closed = closed
        self.handles = []

    def CloseHandle(self, handle) -> None:
        self.handles.append(handle)
        self.closed.set()


def test_pipe_call_times_out_and_poisons_connection(monkeypatch) -> None:
    closed = threading.Event()
    win32file = _Win32File(closed)
    client = transport.PipeClient(shared_secret=b"x" * 32)
    client._handle = 123
    client._win32file = win32file
    client._pywintypes = object()
    monkeypatch.setattr(transport, "_write_frame", lambda *_args: None)

    def _blocked_read(*_args):
        closed.wait(timeout=1.0)
        return None

    monkeypatch.setattr(transport, "_read_frame", _blocked_read)
    started = time.monotonic()

    with pytest.raises(TimeoutError, match="op=ping"):
        client.call(Request(op=OP_PING), timeout_ms=20)

    assert time.monotonic() - started < 0.5
    assert client._handle is None
    assert win32file.handles == [123]


def test_proxy_resets_poisoned_client_after_timeout() -> None:
    class _TimedOutClient:
        def __init__(self) -> None:
            self.closed = False

        def call(self, _request, *, timeout_ms):
            del timeout_ms
            raise TimeoutError("stalled helper")

        def close(self):
            self.closed = True

    client = _TimedOutClient()
    proxy = DisruptionManagerProxy()
    proxy._client = client
    proxy._connected = True
    proxy._helper_spawn_attempted = True

    with pytest.raises(TimeoutError, match="stalled helper"):
        proxy._call(OP_PING)

    assert client.closed is True
    assert proxy._client is None
    assert proxy._connected is False
    assert proxy._helper_spawn_attempted is False


def test_proxy_start_surfaces_helper_rejection(monkeypatch) -> None:
    proxy = DisruptionManagerProxy()
    monkeypatch.setattr(
        proxy,
        "_call",
        lambda _op: Response.failure(
            request_id=1,
            error_code=4,
            error_message="engine not ready",
        ),
    )

    with pytest.raises(RuntimeError, match="engine not ready"):
        proxy.start()


def test_proxy_uses_longer_bounded_timeout_for_disruption_start() -> None:
    calls = []

    class _Client:
        def call(self, request, *, timeout_ms):
            calls.append((request.op, timeout_ms))
            return Response.success(request.request_id, True)

    proxy = DisruptionManagerProxy()
    proxy._client = _Client()
    proxy._connected = True

    assert proxy.disrupt_device("192.168.1.42", ["lag"]) is True
    assert calls == [(OP_DISRUPT_DEVICE, transport.MUTATION_TIMEOUT_MS)]


def test_proxy_keeps_status_queries_on_short_timeout() -> None:
    calls = []

    class _Client:
        def call(self, request, *, timeout_ms):
            calls.append((request.op, timeout_ms))
            return Response.success(request.request_id, {})

    proxy = DisruptionManagerProxy()
    proxy._client = _Client()
    proxy._connected = True

    proxy._call(OP_PING)

    assert calls == [(OP_PING, transport.FRAME_TIMEOUT_MS)]


def test_proxy_state_getter_never_turns_transport_failure_into_empty_state(
    monkeypatch,
) -> None:
    proxy = DisruptionManagerProxy()
    monkeypatch.setattr(
        proxy,
        "_call",
        lambda _op: (_ for _ in ()).throw(TimeoutError("helper stalled")),
    )

    with pytest.raises(TimeoutError, match="helper stalled"):
        proxy.get_disrupted_devices()
