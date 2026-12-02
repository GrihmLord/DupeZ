# app/firewall_helper/ipc_client.py
"""
DisruptionManagerProxy — main-process drop-in replacement for
`app.firewall.clumsy_network_disruptor.disruption_manager` when
DUPEZ_ARCH=split.

Every method maps 1:1 to the in-process manager's API surface so that
`app/core/controller.py` can stay agnostic to transport. Each call:

    1. Builds a Request dataclass.
    2. Sends it via PipeClient.call().
    3. Unwraps the Response and returns result (or default on error).

Lazy-initialised singleton via get_proxy_manager(). The first call
starts or connects to the helper through the split-process transport
and then keeps the controller API surface unchanged.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict, List, Optional

from app.firewall_helper.protocol import (
    ERR_BAD_REQUEST,
    ERR_INTERNAL,
    ERR_NONE,
    ERR_NOT_READY,
    ERR_TIMEOUT,
    ERR_UNKNOWN_OP,
    OP_BLOCK_DEVICE,
    OP_CLEAR_ALL_BLOCKS,
    OP_DISRUPT_DEVICE,
    OP_GET_BLOCKED_IPS,
    OP_GET_DEVICE_STATUS,
    OP_GET_DISRUPTED_DEVICES,
    OP_GET_ENGINE_STATS,
    OP_GET_IP_FORWARDING,
    OP_GET_STATUS,
    OP_HOTKEY_TRIGGER,
    OP_INITIALIZE,
    OP_IS_IP_BLOCKED,
    OP_PING,
    OP_SHUTDOWN,
    OP_START,
    OP_SET_IP_FORWARDING,
    OP_STOP,
    OP_STOP_ALL,
    OP_STOP_DEVICE,
    OP_UNBLOCK_DEVICE,
    Request,
    Response,
)
from app.firewall_helper.transport import (
    FRAME_TIMEOUT_MS,
    MUTATION_TIMEOUT_MS,
    PipeClient,
)

log = logging.getLogger(__name__)

_MUTATING_OPS = frozenset({
    OP_INITIALIZE,
    OP_START,
    OP_STOP,
    OP_DISRUPT_DEVICE,
    OP_STOP_DEVICE,
    OP_STOP_ALL,
    OP_SET_IP_FORWARDING,
    OP_BLOCK_DEVICE,
    OP_UNBLOCK_DEVICE,
    OP_CLEAR_ALL_BLOCKS,
    OP_SHUTDOWN,
})

_HELPER_READY_TIMEOUT_SEC = 90.0

_INITIALIZATION_FAILED = (
    "Privileged helper initialization failed. "
    "Check the helper log and restart DupeZ."
)
_HELPER_STARTUP_ERRORS = {
    "elevation_unavailable": (
        "Privileged helper launch support is unavailable. "
        "Check the installation and restart DupeZ."
    ),
    "elevation_refused": (
        "Privileged helper authorization was refused or could not be completed. "
        "Restart DupeZ to retry authorization."
    ),
    "elevation_failed": (
        "Privileged helper could not be launched. "
        "Check the installation and restart DupeZ."
    ),
    "helper_exited": (
        "Privileged helper exited before becoming ready. "
        "Check the helper log, then restart DupeZ."
    ),
    "readiness_timeout": (
        "Privileged helper did not become ready within 90 seconds after launch. "
        "Check for a pending authorization prompt, then restart DupeZ."
    ),
}


class HelperStartupError(RuntimeError):
    """A locally classified startup failure with no provider error payload."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(_HELPER_STARTUP_ERRORS.get(reason, _INITIALIZATION_FAILED))


class DisruptionManagerProxy:
    """Client-side façade with the same shape as the in-process manager.

    Matches the surface in app/core/controller.py:
        initialize()
        start()
        stop()
        disrupt_device(ip, methods, params, **kwargs) -> bool
        stop_device(ip) -> bool
        stop_all_devices() -> bool
        get_disrupted_devices() -> list[str]
        get_device_status(ip) -> dict
        get_status() -> dict
        get_engine_stats() -> dict
    """

    def __init__(self) -> None:
        self._client: Optional[PipeClient] = None
        self._lock = threading.Lock()
        self._connected = False
        # Spawn idempotency: once we've called ensure_helper_running() in
        # this process lifetime, never call it again. If the first spawn
        # succeeded the helper is still running (it watches parent PID);
        # if it failed, re-spawning would just prompt UAC again and hit
        # the same error. A second helper also collides on the named pipe
        # (FILE_FLAG_FIRST_PIPE_INSTANCE / max_instances=1 → ERROR 231).
        self._helper_spawn_attempted = False
        self._helper_pid: Optional[int] = None
        # 32-byte HMAC key for the mutual handshake (H2 / ADR-0001 §6).
        # Generated once per GUI lifetime; written to the sentinel file
        # for the helper to read on startup. Both sides prove knowledge
        # of this key before any opcode is dispatched.
        self._shared_secret: Optional[bytes] = None
        self._initialization_error = ""

    # ── Lifecycle ──────────────────────────────────────────────────

    @property
    def initialization_error(self) -> str:
        """Safe detail for the most recent unsuccessful initialize call."""
        return self._initialization_error

    def _ensure_helper(self) -> None:
        """Ensure the IPC client is connected to a running helper.

        Try to reconnect first in case this GUI already launched the helper.
        If connection fails before the one allowed spawn attempt, launch the
        helper via ``runas`` and retry the handshake. Persistent
        highest-privilege scheduled tasks are refused.
        """
        if self._connected:
            return
        with self._lock:
            if self._connected:
                return

            import time as _time

            # Allocate a shared secret for this GUI lifetime if not yet
            # done. The very first ensure_helper_running() call will
            # write it to the sentinel so the helper can read it at
            # startup. Subsequent reconnects (helper restart, pipe
            # tear-down) reuse the same secret — the helper caches it
            # in memory after the sentinel is consumed.
            if self._shared_secret is None:
                from app.firewall_helper.auth import generate_token
                self._shared_secret = generate_token()

            # First attempt: reconnect to the helper previously launched by
            # this exact GUI process. A prior-session or manually launched
            # helper fails the server's OS-reported client-PID check.
            self._client = PipeClient(shared_secret=self._shared_secret)
            try:
                self._client.connect(timeout_ms=1500)
                resp = self._client.call(Request(op=OP_PING))
                if resp.ok:
                    self._connected = True
                    log.info("DisruptionManagerProxy connected to existing helper")
                    return
            except Exception:
                log.info("no authenticated helper is available yet")

            # Spawn the helper — but only once per GUI process lifetime.
            # If a prior initialize() already attempted a spawn, don't
            # prompt UAC a second time; just keep retrying the connect
            # against the (presumably still-booting) existing helper.
            if not self._helper_spawn_attempted:
                try:
                    from app.firewall_helper.elevation import (
                        ElevationError,
                        ensure_helper_running,
                    )
                except Exception:
                    raise HelperStartupError("elevation_unavailable") from None

                self._helper_spawn_attempted = True
                try:
                    # Pass the shared secret so elevation.ensure_helper_running
                    # writes the sentinel file before spawning. Without
                    # this, the helper will refuse to start.
                    self._helper_pid = ensure_helper_running(
                        shared_secret=self._shared_secret
                    )
                except ElevationError:
                    raise HelperStartupError("elevation_refused") from None
                except Exception:
                    raise HelperStartupError("elevation_failed") from None
            else:
                log.info(
                    "helper spawn already attempted this session — "
                    "will only retry connect, not re-prompt UAC"
                )

            # Wait for the pipe to appear (helper boot + engine init).
            deadline = _time.monotonic() + _HELPER_READY_TIMEOUT_SEC
            helper_exited = False
            while _time.monotonic() < deadline:
                if self._helper_pid is not None:
                    try:
                        import psutil

                        process = psutil.Process(self._helper_pid)
                        helper_exited = not process.is_running()
                    except Exception as exc:
                        helper_exited = type(exc).__name__ == "NoSuchProcess"
                    if helper_exited:
                        break
                try:
                    self._client = PipeClient(shared_secret=self._shared_secret)
                    self._client.connect(timeout_ms=2000)
                    resp = self._client.call(Request(op=OP_PING))
                    if resp.ok:
                        self._connected = True
                        log.info("DisruptionManagerProxy connected to new helper")
                        return
                except Exception:
                    pass
                _time.sleep(0.25)
            try:
                from app.firewall_helper.auth import discard_token_sentinel

                discard_token_sentinel()
            except Exception:
                pass
            if helper_exited:
                raise HelperStartupError("helper_exited")
            raise HelperStartupError("readiness_timeout")

    def _call(self, op: str, args: Optional[Dict[str, Any]] = None) -> Response:
        self._ensure_helper()
        assert self._client is not None
        request = Request(op=op, args=args or {})
        timeout_ms = (
            MUTATION_TIMEOUT_MS if op in _MUTATING_OPS else FRAME_TIMEOUT_MS
        )
        try:
            return self._client.call(request, timeout_ms=timeout_ms)
        except (ConnectionError, OSError, BrokenPipeError, TimeoutError):
            # Pipe died (or the helper disconnected). Reset the proxy so the
            # NEXT call re-runs _ensure_helper() and, if the helper is still
            # alive, rebuilds the client. A helper that exited is not
            # auto-elevated twice during one GUI lifetime; the user can
            # restart the GUI to make a new explicit elevation attempt.
            # Without this reset the
            # proxy is stuck: _connected stays True, so _ensure_helper
            # short-circuits, and every subsequent call hits a dead pipe
            # and returns False forever until GUI restart.
            log.warning("pipe peer lost — resetting proxy for reconnect")
            try:
                if self._client is not None:
                    self._client.close()
            except Exception:
                pass
            self._client = None
            self._connected = False
            self._helper_pid = None
            # Allow a fresh spawn attempt on reconnect — the one-shot
            # spawn guard is there to prevent UAC spam during a single
            # boot sequence, not to prevent recovery after a crash.
            self._helper_spawn_attempted = False
            raise

    # ── API — matches in-process manager 1:1 ───────────────────────

    def initialize(self) -> bool:
        self._initialization_error = ""
        try:
            resp = self._call(OP_INITIALIZE)
            if resp.ok and resp.result:
                return True
            if resp.ok:
                self._initialization_error = (
                    "Privileged helper could not initialize the disruption engine. "
                    "Check the helper log for the cause."
                )
            else:
                self._initialization_error = {
                    ERR_BAD_REQUEST: (
                        "Privileged helper rejected the initialization request. "
                        "Check that the app and helper come from the same installation."
                    ),
                    ERR_UNKNOWN_OP: (
                        "Privileged helper does not support the initialization request. "
                        "Check that the app and helper come from the same installation."
                    ),
                    ERR_INTERNAL: _INITIALIZATION_FAILED,
                    ERR_NOT_READY: (
                        "Privileged helper is not ready to initialize the disruption engine. "
                        "Check the helper log and restart DupeZ."
                    ),
                    ERR_TIMEOUT: (
                        "Privileged helper reported an initialization timeout. "
                        "Check the helper log and restart DupeZ."
                    ),
                }.get(resp.error_code, _INITIALIZATION_FAILED)
        except HelperStartupError as exc:
            self._initialization_error = _HELPER_STARTUP_ERRORS.get(
                exc.reason, _INITIALIZATION_FAILED
            )
        except TimeoutError:
            self._initialization_error = (
                "Privileged helper timed out while initializing the disruption engine. "
                "Check the helper log and restart DupeZ."
            )
        except (ConnectionError, OSError):
            self._initialization_error = (
                "Connection to the privileged helper was lost during initialization. "
                "Restart DupeZ to retry."
            )
        except Exception:
            self._initialization_error = _INITIALIZATION_FAILED
        log.error("proxy.initialize failed: %s", self._initialization_error)
        return False

    def start(self) -> None:
        """Activate the manager. Void-style to match the real manager's
        clean-interface contract — returns None; raises on hard failure."""
        resp = self._call(OP_START)
        if not resp.ok or not resp.result:
            message = resp.error_message or "helper rejected engine start"
            log.error("proxy.start failed: %s", message)
            raise RuntimeError(message)

    def stop(self) -> None:
        """Deactivate the manager. Void-style to match the real contract."""
        try:
            resp = self._call(OP_STOP)
            if not resp.ok:
                log.error("proxy.stop failed: %s", resp.error_message)
        except Exception as e:
            log.error("proxy.stop failed: %s", e)

    def disrupt_device(
        self,
        ip: str,
        methods: Optional[List[str]] = None,
        params: Optional[Dict] = None,
        **kwargs: Any,
    ) -> bool:
        try:
            args = {
                "ip": ip,
                "methods": methods,
                "params": params,
                "kwargs": kwargs,
            }
            resp = self._call(OP_DISRUPT_DEVICE, args)
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.disrupt_device failed: %s", e)
            return False

    def stop_device(self, ip: str) -> bool:
        try:
            resp = self._call(OP_STOP_DEVICE, {"ip": ip})
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.stop_device failed: %s", e)
            return False

    def stop_all_devices(self) -> bool:
        try:
            resp = self._call(OP_STOP_ALL)
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.stop_all_devices failed: %s", e)
            return False

    def get_disrupted_devices(self) -> List[str]:
        try:
            resp = self._call(OP_GET_DISRUPTED_DEVICES)
            if not resp.ok:
                raise RuntimeError(
                    resp.error_message or "helper rejected disrupted-device query"
                )
            if not isinstance(resp.result, list):
                raise TypeError("helper returned invalid disrupted-device state")
            return [str(x) for x in resp.result]
        except Exception as e:
            log.error("proxy.get_disrupted_devices failed: %s", e)
            raise

    def get_device_status(self, ip: str) -> Dict:
        try:
            resp = self._call(OP_GET_DEVICE_STATUS, {"ip": ip})
            if not resp.ok:
                raise RuntimeError(
                    resp.error_message or "helper rejected device-status query"
                )
            if not isinstance(resp.result, dict):
                raise TypeError("helper returned invalid device status")
            return resp.result
        except Exception as e:
            log.error("proxy.get_device_status failed: %s", e)
            raise

    def get_status(self) -> Dict:
        try:
            resp = self._call(OP_GET_STATUS)
            if not resp.ok:
                raise RuntimeError(
                    resp.error_message or "helper rejected engine-status query"
                )
            if not isinstance(resp.result, dict):
                raise TypeError("helper returned invalid engine status")
            return resp.result
        except Exception as e:
            log.error("proxy.get_status failed: %s", e)
            raise

    def get_engine_stats(self) -> Dict:
        try:
            resp = self._call(OP_GET_ENGINE_STATS)
            if not resp.ok:
                raise RuntimeError(
                    resp.error_message or "helper rejected engine-stats query"
                )
            if not isinstance(resp.result, dict):
                raise TypeError("helper returned invalid engine telemetry")
            return resp.result
        except Exception as e:
            log.error("proxy.get_engine_stats failed: %s", e)
            raise

    def get_ip_forwarding_state(self) -> bool:
        """Return the helper host's current IPv4 forwarding state."""
        try:
            resp = self._call(OP_GET_IP_FORWARDING)
            if not resp.ok:
                raise RuntimeError(
                    resp.error_message or "helper rejected forwarding query"
                )
            if not isinstance(resp.result, bool):
                raise TypeError("helper returned invalid forwarding state")
            return resp.result
        except Exception as e:
            log.error("proxy.get_ip_forwarding_state failed: %s", e)
            raise

    def set_ip_forwarding(self, enabled: bool) -> bool:
        """Set IPv4 forwarding in the elevated helper process."""
        try:
            resp = self._call(
                OP_SET_IP_FORWARDING,
                {"enabled": bool(enabled)},
            )
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.set_ip_forwarding failed: %s", e)
            return False

    def hotkey_trigger(self, action: str, payload: Optional[Dict] = None) -> bool:
        """Recorder / GodMode hotkey bridge — main-side global hook fires
        this to the helper's module chain. Budget: p999 < 100 µs, which is
        negligible against the ~100 ms human-perception floor."""
        try:
            resp = self._call(
                OP_HOTKEY_TRIGGER,
                {"action": action, "payload": payload or {}},
            )
            return bool(resp.ok)
        except Exception as e:
            log.error("proxy.hotkey_trigger failed: %s", e)
            return False

    # ── Blocker (netsh) proxy methods ──────────────────────────────

    def block_device(self, ip: str, block: bool = True) -> bool:
        try:
            op = OP_BLOCK_DEVICE if block else OP_UNBLOCK_DEVICE
            resp = self._call(op, {"ip": ip})
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.block_device failed: %s", e)
            return False

    def unblock_device(self, ip: str) -> bool:
        return self.block_device(ip, block=False)

    def is_ip_blocked(self, ip: str) -> bool:
        try:
            resp = self._call(OP_IS_IP_BLOCKED, {"ip": ip})
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.is_ip_blocked failed: %s", e)
            return False

    def clear_all_dupez_blocks(self) -> bool:
        try:
            resp = self._call(OP_CLEAR_ALL_BLOCKS)
            return bool(resp.ok and resp.result)
        except Exception as e:
            log.error("proxy.clear_all_dupez_blocks failed: %s", e)
            return False

    def get_blocked_ips(self) -> List[str]:
        try:
            resp = self._call(OP_GET_BLOCKED_IPS)
            if not resp.ok:
                raise RuntimeError(
                    resp.error_message or "helper rejected firewall-state query"
                )
            if not isinstance(resp.result, list):
                raise TypeError("helper returned invalid firewall state")
            return [str(x) for x in resp.result]
        except Exception as e:
            log.error("proxy.get_blocked_ips failed: %s", e)
            raise

    def shutdown_helper(self) -> None:
        """Ask the helper to exit cleanly. Used on GUI shutdown."""
        try:
            self._call(OP_SHUTDOWN)
        except Exception:
            pass
        if self._client is not None:
            self._client.close()
            self._client = None
        self._connected = False


# ── Singleton accessor ─────────────────────────────────────────────────

_proxy_singleton: Optional[DisruptionManagerProxy] = None
_proxy_lock = threading.Lock()


def get_proxy_manager() -> DisruptionManagerProxy:
    global _proxy_singleton
    if _proxy_singleton is None:
        with _proxy_lock:
            if _proxy_singleton is None:
                _proxy_singleton = DisruptionManagerProxy()
    return _proxy_singleton
