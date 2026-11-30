"""Device discovery regressions; every Windows subprocess is mocked."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.core import safe_subprocess
from app.gpc import device_bridge


def _response(payload):
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return SimpleNamespace(stdout=encoded.decode("ascii") + "\r\n")


@pytest.fixture
def cim(monkeypatch):
    monkeypatch.setattr(device_bridge.DeviceDetector, "_scan_pyserial", lambda _self: [])
    resolve = Mock(return_value=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    run = Mock(return_value=_response([]))
    warning = Mock()
    monkeypatch.setattr(safe_subprocess, "resolve_system_binary", resolve)
    monkeypatch.setattr(safe_subprocess, "run", run)
    monkeypatch.setattr(device_bridge, "log_warning", warning)
    return SimpleNamespace(resolve=resolve, run=run, warning=warning)


def test_serial_discovery_does_not_launch_fallback(cim, monkeypatch):
    expected = [device_bridge.ScriptDevice(name="Serial device", port="COM7")]
    monkeypatch.setattr(device_bridge.DeviceDetector, "_scan_pyserial", lambda _self: expected)

    assert device_bridge.DeviceDetector()._scan_windows() is expected
    cim.resolve.assert_not_called()
    cim.run.assert_not_called()


def test_cim_query_uses_one_bounded_trusted_local_process(cim):
    assert device_bridge.DeviceDetector()._scan_windows() == []

    cim.resolve.assert_called_once_with(
        "powershell", subdirectory=("WindowsPowerShell", "v1.0"),
    )
    cim.run.assert_called_once()
    argv = cim.run.call_args.args[0]
    assert argv[:4] == [cim.resolve.return_value, "-NoProfile", "-NonInteractive", "-Command"]
    script = argv[4]
    assert "CimCmdlets\\Get-CimInstance -ClassName Win32_PnPEntity" in script
    assert "Present = TRUE" in script
    assert "VID[_]2508" in script and "VID[_]2F0A" in script
    assert "-ComputerName" not in script and "-CimSession" not in script
    assert "$PSModuleAutoLoadingPreference = 'None'" in script
    assert '"$PSHOME\\Modules\\CimCmdlets\\CimCmdlets.psd1"' in script
    assert '"$PSHOME\\Modules\\Microsoft.PowerShell.Utility\\Microsoft.PowerShell.Utility.psd1"' in script
    assert "-OperationTimeoutSec 8" in script
    assert cim.run.call_args.kwargs == {
        "timeout": 10.0,
        "expect_returncode": (0,),
        "intent": "gpc.cim_enumerate_script_devices",
    }
    cim.warning.assert_not_called()


@pytest.mark.parametrize("singleton", [False, True])
def test_cim_preserves_structured_names_and_device_identifiers(cim, singleton):
    row = {
        "Name": 'Cronus Zen, édition "USB"',
        "DeviceID": r"USB\VID_2508&PID_001a\UNEXPOSED_SERIAL",
        "Present": True,
    }
    cim.run.return_value = _response(row if singleton else [row])

    devices = device_bridge.DeviceDetector()._scan_windows()

    assert len(devices) == 1
    assert devices[0] == device_bridge.ScriptDevice(
        name=row["Name"], vid="2508", pid="001A", device_type="zen", connected=True,
    )
    assert devices[0].serial_number == ""  # A PnP instance ID is not a serial number.
    cim.warning.assert_not_called()


def test_cim_filters_absent_unrelated_malformed_and_duplicate_rows(cim):
    good = {"Name": "Titan Two", "DeviceID": r"USB\VID_2f0a&PID_0002\A", "Present": True}
    cim.run.return_value = _response([
        good,
        dict(good, DeviceID=good["DeviceID"].upper()),
        dict(good, Present=False),
        dict(good, Present="true"),
        dict(good, DeviceID=r"USB\VID_0001&PID_0002\A"),
        dict(good, DeviceID=r"USB\VID_2F0AB&PID_0002\A"),
        dict(good, DeviceID=r"USB\NOTVID_2F0A&PID_0002\A"),
        dict(good, DeviceID=None),
        {"DeviceID": good["DeviceID"]},
        None,
        "VID_2F0A",
    ])

    devices = device_bridge.DeviceDetector()._scan_windows()

    assert len(devices) == 1
    assert devices[0].vid == "2F0A"
    assert devices[0].pid == "0002"
    assert devices[0].device_type == "titan2"
    cim.warning.assert_not_called()


@pytest.mark.parametrize("name", [None, "", "  ", 42])
def test_cim_falls_back_for_missing_description(cim, name):
    cim.run.return_value = _response([
        {"Name": name, "DeviceID": r"HID\VID_2508&PID_1234\A", "Present": True},
    ])

    device, = device_bridge.DeviceDetector()._scan_windows()

    assert device.name == "GPC Script Device"
    assert device.device_type == "cronus_other"


def test_cim_never_interpolates_invalid_vendor_identifiers(cim, monkeypatch):
    monkeypatch.setattr(device_bridge, "SUPPORTED_VIDS", ("2508", "2508", "2f0a", "');exit 0;#", None))

    assert device_bridge.DeviceDetector()._scan_windows() == []

    script = cim.run.call_args.args[0][4]
    assert "');exit 0;#" not in script
    assert script.count("VID[_]2508") == 1
    assert "VID[_]2F0A" in script


def test_cim_does_not_launch_without_valid_vendor_identifiers(cim, monkeypatch):
    monkeypatch.setattr(device_bridge, "SUPPORTED_VIDS", ("';exit", None))

    assert device_bridge.DeviceDetector()._scan_windows() == []

    cim.resolve.assert_not_called()
    cim.run.assert_not_called()


@pytest.mark.parametrize("stdout", [
    "",
    "not base64!",
    base64.b64encode(b"not json").decode("ascii"),
    base64.b64encode(b"null").decode("ascii"),
    base64.b64encode(b'"not rows"').decode("ascii"),
    base64.b64encode(b"\xff").decode("ascii"),
    "A" * (1024 * 1024 + 1),
], ids=["empty", "invalid-base64", "invalid-json", "null", "scalar", "invalid-utf8", "oversized"])
def test_cim_malformed_response_is_unavailable_without_raw_output(cim, stdout):
    cim.run.return_value = SimpleNamespace(stdout=stdout)
    detector = device_bridge.DeviceDetector()

    assert detector._scan_windows() == []
    assert detector._scan_windows() == []

    cim.warning.assert_called_once_with(
        "DeviceDetector: Windows device discovery unavailable (suppressing repeats)",
    )


@pytest.mark.parametrize("failure", ["resolver", "query"])
def test_cim_unavailable_provider_is_nonfatal_and_retried(cim, failure):
    operation = cim.resolve if failure == "resolver" else cim.run
    original = operation.return_value
    operation.side_effect = safe_subprocess.SafeSubprocessError("private provider diagnostics")
    detector = device_bridge.DeviceDetector()

    assert detector._scan_windows() == []
    operation.side_effect = None
    operation.return_value = original
    assert detector._scan_windows() == []

    cim.warning.assert_called_once_with(
        "DeviceDetector: Windows device discovery unavailable (suppressing repeats)",
    )
