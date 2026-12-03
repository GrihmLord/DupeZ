"""Explicit interpreter targets for isolated engineering profiles only.

These definitions never change the canonical release target or its security gate.
Only the ordinary, GIL-enabled Windows x64 CPython builds are admitted.
"""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import sysconfig

DEFAULT_TARGET = "windows-cpython-3.13.17-x64"
CP314_TARGET = "windows-cpython-3.14.10-x64"
TARGET_VERSIONS = {DEFAULT_TARGET: (3, 13, 17), CP314_TARGET: (3, 14, 10)}
CP314_SIP_PIN = {
    "filename": "pyqt6_sip-13.13.1-cp314-cp314-win_amd64.whl",
    "url": "https://files.pythonhosted.org/packages/29/5c/bd1a36a72c0d217ef67edc571c07ea83d9de6ad765d711530ebfca3ceec8/pyqt6_sip-13.13.1-cp314-cp314-win_amd64.whl",
    "size": 55454,
    "sha256": "f2f18b1410676b6a7651862ce99d17ba56b7c113fdbae2c231b395d69f0224d3",
}


def version(target: str) -> tuple[int, int, int]:
    try:
        return TARGET_VERSIONS[target]
    except (KeyError, TypeError) as error:
        raise ValueError("Unreviewed engineering Python target") from error


def environment(target: str) -> dict[str, str]:
    numbers = version(target)
    result = {"implementation_name": "cpython", "os_name": "nt", "platform_machine": "AMD64",
              "platform_python_implementation": "CPython", "platform_system": "Windows",
              "sys_platform": "win32", "extra": ""}
    result.update(implementation_version=".".join(map(str, numbers)),
                  python_full_version=".".join(map(str, numbers)),
                  python_version=".".join(map(str, numbers[:2])))
    return result


def metadata(target: str) -> dict:
    return {"id": target, "pep508_environment": environment(target)}


def wheel_tags(target: str) -> set:
    from packaging.tags import compatible_tags, cpython_tags
    major, minor, _patch = version(target)
    abi = f"cp{major}{minor}"
    tags = set(cpython_tags((major, minor), abis=[abi], platforms=["win_amd64"]))
    tags.update(compatible_tags((major, minor), interpreter=abi, platforms=["win_amd64"]))
    return tags


def require_runtime(target: str) -> None:
    expected = version(target)
    if (sys.platform != "win32" or sys.implementation.name != "cpython"
            or sys.version_info[:3] != expected or struct.calcsize("P") != 8
            or sysconfig.get_config_var("Py_GIL_DISABLED")
            or not getattr(sys, "_is_gil_enabled", lambda: True)()):
        raise ValueError(f"Installation requires the reviewed Windows x64 GIL-enabled CPython {'.'.join(map(str, expected))} interpreter")
    if target == CP314_TARGET and sysconfig.get_platform() != "win-amd64":
        raise ValueError("Engineering Python target requires Windows AMD64, not another 64-bit architecture")


def parse_lock_entries(path: Path, target: str) -> list:
    """Project strict locked entries onto one reviewed, host-independent target."""
    from packaging.markers import Marker
    from scripts import verify_requirements_lock as locks
    selected = []
    marker_environment = environment(target)
    for entry in locks.parse_lock_entries(path):
        undefined = locks._marker_variables(entry.marker) - marker_environment.keys()
        if undefined:
            raise ValueError(f"Lock marker uses undefined engineering target variables: {', '.join(sorted(undefined))}")
        if not entry.marker or Marker(entry.marker).evaluate(environment=marker_environment):
            selected.append(entry)
    return selected
