"""Shared pytest fixtures for DupeZ test suite."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent
_REPO_BASETEMP_ROOT = _REPO_ROOT / ".pytest-tmp"


def pytest_configure(config):
    """Session-start setup: basetemp pin + v5.7.6 test isolation."""
    if not getattr(config.option, "basetemp", None):
        # Pytest recursively clears its basetemp at startup.  A single shared
        # path therefore races when two supported-version or audit jobs use
        # the same checkout.  Keep every process under the ignored repository
        # root, but give it an independently clearable directory.
        _REPO_BASETEMP_ROOT.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = str(
            _REPO_BASETEMP_ROOT / f"session-{os.getpid()}"
        )

    # Never let config persistence mutate tracked source files. Patch only
    # app.config's persistence targets so data/backup path tests retain their
    # normal source-checkout semantics.
    runtime_root = Path(tempfile.mkdtemp(prefix="dupez-pytest-config-"))
    local_appdata = runtime_root / "localappdata"
    local_appdata.mkdir(parents=True, exist_ok=True)
    os.environ["LOCALAPPDATA"] = str(local_appdata)
    from app import config as config_module

    config_module.CONFIG_PATH = str(runtime_root / "settings.json")
    config_module.HMAC_PATH = str(runtime_root / "settings.json.hmac")

    # v5.7.6 -- redirect the global audit singleton to a per-session
    # tempdir BEFORE any test imports trigger get_audit_logger().
    # The TAMPER sentinel persists across processes by design, so
    # without this redirection a prior sealed session would block
    # every audit-emitting test until --reset-audit. Tests must never
    # depend on operator action.
    try:
        _td = tempfile.mkdtemp(prefix="dupez-audit-test-")
        from app.logs import audit as _audit_mod
        _audit_mod._audit_logger = _audit_mod.AuditLogger(audit_dir=_td)
        sys.stderr.write(
            f"[conftest] audit singleton -> {_td} sealed="
            f"{_audit_mod._audit_logger.sealed}\n"
        )
    except Exception as exc:
        raise pytest.UsageError(
            "could not establish isolated audit logging for the test session"
        ) from exc


@pytest.fixture
def layout_qapp(monkeypatch):
    """Use desktop font metrics even when offscreen Qt has no system fonts."""
    from PyQt6.QtGui import QFontDatabase
    from PyQt6.QtWidgets import QApplication

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    font_ids = []
    try:
        if os.name == "nt":
            font_dir = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
            for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf"):
                font_path = font_dir / name
                if font_path.is_file():
                    font_id = QFontDatabase.addApplicationFont(str(font_path))
                    if font_id >= 0:
                        font_ids.append(font_id)
        yield app
    finally:
        for font_id in font_ids:
            QFontDatabase.removeApplicationFont(font_id)


@pytest.fixture
def profiles_dir(tmp_path):
    d = tmp_path / "profiles"
    d.mkdir()
    return str(d)


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture(autouse=True)
def isolate_operation_journal(monkeypatch, tmp_path):
    """Never let tests write the host user's crash-recovery marker."""
    from app.core import operation_journal

    path = tmp_path / "recovery" / "active-operation.json"
    monkeypatch.setattr(operation_journal, "default_journal_path", lambda: path)
