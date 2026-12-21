"""Tests for redacted support bundle generation."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.diagnostics import CheckResult, CheckStatus
from app.core.support_bundle import (
    build_support_bundle,
    sanitize_support_value,
    write_support_bundle,
)


def _write(path: Path, text: str = "{}") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_support_bundle_redacts_paths_ips_and_macs(monkeypatch, tmp_path: Path) -> None:
    from app.core import support_bundle

    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\ExampleUser\AppData\Local")
    monkeypatch.setattr(
        support_bundle,
        "run_all_checks",
        lambda: [
            CheckResult(
                name="Network",
                status=CheckStatus.WARN,
                message=(
                    r"target 192.168.1.55 at C:\Users\ExampleUser\AppData\Local "
                    "mac aa:bb:cc:dd:ee:ff"
                ),
            ),
        ],
    )
    _write(tmp_path / "audit.jsonl", "{}\n")

    payload = build_support_bundle(data_dir=tmp_path)
    rendered = json.dumps(payload)

    assert payload["schema"] == "dupez.support_bundle.v1"
    assert "192.168.1.55" not in rendered
    assert "192.168.1.x" in rendered
    assert "aa:bb:cc:dd:ee:ff" not in rendered
    assert "aa:bb:cc:**:**:**" in rendered
    assert r"C:\Users\ExampleUser" not in rendered
    assert "%LOCALAPPDATA%" in rendered
    assert payload["privacy_inventory"]["total_files"] == 1
    assert payload["privacy_inventory"]["items"] == []
    assert payload["privacy_inventory"]["omitted_items"] == 1
    assert payload["retention"]["eligible_files"] == 0
    assert "packet-capture" in payload["retention"]["rules_days"]
    assert payload["storage"]["schema"] == "dupez.storage-status.v1"
    assert payload["secret_store"]["included"] is False


def test_support_bundle_file_list_is_opt_in(monkeypatch, tmp_path: Path) -> None:
    from app.core import support_bundle

    monkeypatch.setattr(support_bundle, "run_all_checks", lambda: [])
    _write(tmp_path / "audit.jsonl", "{}\n")

    payload = build_support_bundle(data_dir=tmp_path, include_file_list=True)

    assert payload["privacy_inventory"]["include_file_list"] is True
    assert payload["privacy_inventory"]["omitted_items"] == 0
    assert payload["privacy_inventory"]["items"][0]["rel_path"] == "audit.jsonl"


def test_support_bundle_uses_the_retention_inventory(monkeypatch, tmp_path: Path) -> None:
    from app.core import support_bundle

    build_retention_plan = support_bundle.build_retention_plan

    def add_expired_audit_file(**kwargs):
        audit_file = _write(tmp_path / "audit.jsonl", "{}")
        old_timestamp = time.time() - 365 * 24 * 60 * 60
        os.utime(audit_file, (old_timestamp, old_timestamp))
        return build_retention_plan(**kwargs)

    monkeypatch.setattr(support_bundle, "build_retention_plan", add_expired_audit_file)

    payload = build_support_bundle(
        data_dir=tmp_path, include_file_list=True, diagnostic_results=[]
    )

    inventory = payload["privacy_inventory"]
    retention = payload["retention"]
    assert inventory["total_files"] == retention["eligible_files"] == 1
    assert inventory["total_bytes"] == retention["eligible_bytes"] == 2
    assert inventory["by_category"] == retention["eligible_by_category"] == {"audit": 1}
    assert inventory["items"][0]["rel_path"] == "audit.jsonl"


def test_bundle_survives_a_file_rotating_during_inventory(monkeypatch, tmp_path):
    rotating = _write(tmp_path / "audit.jsonl")
    _write(tmp_path / "scheduler.json")
    resolve = Path.resolve

    def rotate_after_lookup(path, *args, **kwargs):
        resolved = resolve(path, *args, **kwargs)
        if path == rotating and path.exists():
            path.rename(tmp_path / "rotated")
        return resolved

    monkeypatch.setattr(Path, "resolve", rotate_after_lookup)
    payload = build_support_bundle(data_dir=tmp_path, diagnostic_results=[])

    assert payload["privacy_inventory"]["by_category"] == {"scheduler": 1}
    assert payload["privacy_inventory"]["total_bytes"] == 2
    assert payload["retention"]["eligible_files"] == 0


def test_support_bundle_keeps_storage_health_without_absolute_paths(monkeypatch, tmp_path: Path) -> None:
    from app.core import app_paths
    from app.core.storage_status import build_storage_status

    private_root = tmp_path / "private-workspace-label"
    private_root.mkdir()
    legacy = tmp_path / "private-install-label"
    monkeypatch.setenv("DUPEZ_USER_ROOT", str(private_root))
    monkeypatch.setenv("DUPEZ_FORCE_USER_DATA", "1")
    monkeypatch.setattr(app_paths, "legacy_runtime_root", lambda: legacy)

    local_status = build_storage_status()
    assert local_status["roots"]["user_root"]["path"] == str(private_root)
    assert local_status["runtime"]["legacy_runtime_root"] == str(legacy)

    bundle = build_support_bundle(data_dir=tmp_path / "data", diagnostic_results=[])
    storage = bundle["storage"]
    assert storage["roots"]["user_root"]["exists"] is True
    assert storage["runtime"]["installed"] is True
    assert all("path" not in item for item in storage["roots"].values())
    assert all("marker" not in item for item in storage["migration"]["markers"].values())
    rendered = json.dumps(bundle)
    assert "private-workspace-label" not in rendered
    assert "private-install-label" not in rendered
    assert bundle["privacy_inventory"]["include_file_list"] is False


def test_write_support_bundle_creates_json_file(monkeypatch, tmp_path: Path) -> None:
    from app.core import support_bundle

    checks = [
        CheckResult(
            name="Network",
            status=CheckStatus.WARN,
            message="Observed endpoint [fe80::5%adapter-label]:8443",
        ),
    ]
    monkeypatch.setattr(support_bundle, "run_all_checks", lambda: checks)
    result = write_support_bundle(output_dir=tmp_path, data_dir=tmp_path)

    assert result.path is not None
    assert result.path.exists()
    rendered = result.path.read_text(encoding="utf-8")
    loaded = json.loads(rendered)
    assert loaded["schema"] == "dupez.support_bundle.v1"
    assert loaded == result.payload
    assert "[IPv6-redacted]:8443" in rendered
    assert "fe80::5" not in rendered
    assert "adapter-label" not in rendered


def test_explicit_support_bundle_path_is_json_and_never_overwritten(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from app.core import support_bundle

    monkeypatch.setattr(support_bundle, "run_all_checks", lambda: [])
    requested = tmp_path / "chosen-name"

    result = write_support_bundle(
        output_path=requested,
        data_dir=tmp_path,
    )

    assert result.path == tmp_path / "chosen-name.json"
    original = result.path.read_bytes()
    with pytest.raises(FileExistsError):
        write_support_bundle(output_path=result.path, data_dir=tmp_path)
    assert result.path.read_bytes() == original


def test_default_support_bundle_collision_uses_a_new_filename(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from app.core import support_bundle

    monkeypatch.setattr(support_bundle, "run_all_checks", lambda: [])
    monkeypatch.setattr(
        support_bundle,
        "_utc_stamp",
        lambda _now=None: "20260824T120000Z",
    )
    existing = tmp_path / "support-bundle-20260824T120000Z.json"
    existing.write_text("do not overwrite", encoding="utf-8")

    result = write_support_bundle(output_dir=tmp_path, data_dir=tmp_path)

    assert existing.read_text(encoding="utf-8") == "do not overwrite"
    assert result.path == tmp_path / "support-bundle-20260824T120000Z-01.json"


def test_default_support_bundle_path_is_deterministic(tmp_path: Path) -> None:
    from app.core.support_bundle import default_support_bundle_path

    path = default_support_bundle_path(
        output_dir=tmp_path,
        now=datetime(2026, 8, 24, 12, 34, 56, tzinfo=timezone.utc),
    )

    assert path == tmp_path / "support-bundle-20260824T123456Z.json"


def test_default_support_bundle_path_uses_per_user_data_directory(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from app.core import support_bundle

    monkeypatch.setattr(support_bundle, "_default_data_dir", lambda: tmp_path)

    path = support_bundle.default_support_bundle_path(
        now=datetime(2026, 8, 24, 12, 34, 56, tzinfo=timezone.utc),
    )

    assert path.parent == tmp_path


def test_unserializable_values_fail_before_any_bundle_file_is_created(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from app.core import support_bundle

    class _SecretBearingObject:
        def __str__(self) -> str:
            return "should-not-be-rendered"

    monkeypatch.setattr(
        support_bundle,
        "build_support_bundle",
        lambda **_kwargs: {"unsafe": _SecretBearingObject()},
    )

    with pytest.raises(TypeError):
        write_support_bundle(output_dir=tmp_path)

    assert list(tmp_path.glob("support-bundle-*.json")) == []


def test_supplied_diagnostics_are_reused_without_rerunning_checks(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from app.core import support_bundle

    monkeypatch.setattr(
        support_bundle,
        "run_all_checks",
        lambda: (_ for _ in ()).throw(AssertionError("must not rerun")),
    )
    supplied = [
        CheckResult(
            name="Existing result",
            status=CheckStatus.PASS,
            message="already collected",
        )
    ]

    payload = build_support_bundle(
        data_dir=tmp_path,
        diagnostic_results=supplied,
    )

    assert payload["diagnostics"]["summary"] == {
        "pass": 1,
        "warn": 0,
        "fail": 0,
    }
    assert payload["diagnostics"]["results"][0]["name"] == "Existing result"


def test_support_sanitizer_removes_webhook_bearer_path() -> None:
    url = "https://discord.com/api/" + "webhooks/123/support-test"

    sanitized = sanitize_support_value({
        "audit_webhook": {"url": url},
        "diagnostic_message": f"transport failed for {url}",
    })

    rendered = json.dumps(sanitized)
    assert url not in rendered
    assert "support-test" not in rendered
    assert sanitized["audit_webhook"]["url"] == (
        "https://discord.com/[REDACTED]"
    )
    assert sanitized["diagnostic_message"] == (
        "transport failed for https://discord.com/[REDACTED]"
    )


@pytest.mark.parametrize("address", (
    "2001:0db8:0000:0001:0002:0003:0004:1234",
    "2001:db8::1234",
    "::ffff:192.0.2.17",
    "::1",
    "fe80::a%12",
    "fe80::a%adapter-label",
))
def test_support_bundle_masks_ipv6_literals_without_losing_log_punctuation(address):
    payload = {"message": f"At 12:34:56 got a reply from {address}."}
    sanitized = sanitize_support_value(payload)

    assert sanitized["message"] == "At 12:34:56 got a reply from IPv6-redacted."
    assert sanitize_support_value(sanitized) == sanitized


def test_support_bundle_masks_ipv6_before_a_sentence_colon():
    message = "At 12:34:56: peer 2001:db8::5: timed out, gateway fe80::: unreachable"

    assert sanitize_support_value(message) == (
        "At 12:34:56: peer IPv6-redacted: timed out, gateway IPv6-redacted: unreachable"
    )


def test_support_bundle_masks_ipv6_url_hosts_and_skips_address_keys():
    payload = {
        "endpoint_url": "https://[fe80::a%2512]:8443/private?request=fixture",
        "message": (
            "connected to [2001:db8::5]:8080 using 192.0.2.3 "
            "and aa:bb:cc:dd:ee:ff"
        ),
        "counts": {"2001:db8::5": 24, "total": 1},
    }
    sanitized = sanitize_support_value(payload)

    assert sanitized["endpoint_url"] == "https://ipv6-redacted.invalid:8443/[REDACTED]"
    assert sanitized["message"] == (
        "connected to [IPv6-redacted]:8080 using 192.0.2.x "
        "and aa:bb:cc:**:**:**"
    )
    assert sanitized["counts"] == {"total": 1}
    assert sanitize_support_value(sanitized) == sanitized


def test_support_sanitizer_omits_dynamic_keys_containing_private_data():
    from app.core.secrets_manager import get_scrubber

    fixture = "".join(("fixture-", "opaque-", "mapping-name"))
    scrubber = get_scrubber()
    scrubber.register(fixture)
    try:
        payload = {
            "schema": "dupez.support_bundle.v1",
            "counts": [{
                "192.0.2.31": 1,
                "192.0.2.32": 2,
                "aa:bb:cc:dd:ee:ff": 3,
                r"C:\Users\DiagnosticFixture\report.json": 4,
                "https://example.test/private?ref=case-fixture": 5,
                f"password={fixture}": 6,
                fixture: 7,
                "total": 8,
                "api_key": fixture,
            }],
        }
        sanitized = sanitize_support_value(payload)
    finally:
        scrubber.unregister(fixture)

    assert sanitized == {
        "schema": "dupez.support_bundle.v1",
        "counts": [{"total": 8, "api_key": "[REDACTED]"}],
    }
    assert sanitize_support_value(sanitized) == sanitized


def test_write_support_bundle_does_not_publish_an_empty_redacted_report(monkeypatch, tmp_path):
    from app.core import support_bundle

    target = tmp_path / "exports" / "support.json"
    monkeypatch.setattr(support_bundle, "build_support_bundle", lambda **_kwargs: {"192.0.2.31": 2})

    with pytest.raises(ValueError, match="no exportable fields"):
        write_support_bundle(output_path=target)
    assert not target.parent.exists()


@pytest.mark.parametrize("payload", [
    ["unexpected"],
    {"sample": float("nan")},
    {"samples": [float("inf"), -float("inf")]},
])
def test_invalid_bundle_is_rejected_before_creating_output_directory(
    monkeypatch, tmp_path, payload,
):
    from app.core import support_bundle

    folder = tmp_path / "exports"
    monkeypatch.setattr(support_bundle, "build_support_bundle", lambda **_kwargs: payload)

    with pytest.raises((TypeError, ValueError)):
        write_support_bundle(output_dir=folder)
    assert not folder.exists()


@pytest.mark.parametrize(("message", "expected"), [
    ('details {"access_token": "sample value", "count": 2}',
     'details {"access_token": "[REDACTED]", "count": 2}'),
    ("client_secret=sample", "client_secret=[REDACTED]"),
    ("auth_token=sample", "auth_token=[REDACTED]"),
    ("token:\n  sample", "token:\n  [REDACTED]"),
    ("refreshToken=sample retry", "refreshToken=[REDACTED] retry"),
    ("token=sample retry", "token=[REDACTED] retry"),
    ("Authorization: Bearer sample", "Authorization: [REDACTED]"),
    ("Authorization: Basic sample", "Authorization: [REDACTED]"),
    ("Authorization:\n  Bearer sample", "Authorization:\n  [REDACTED]"),
    ("Cookie: a=sample; b=other\nretry", "Cookie: [REDACTED]\nretry"),
])
def test_log_redaction_is_stable_across_report_and_export(message, expected):
    assert sanitize_support_value(message) == expected
    assert sanitize_support_value(expected) == expected


def test_redact_escaped_quotes_in_a_logged_python_mapping():
    sample = """sample's "quoted" value"""
    message = f"details {dict(api_key=sample, count=2)}"
    expected = "details {'api_key': '[REDACTED]', 'count': 2}"

    assert sanitize_support_value(message) == expected
    assert sanitize_support_value(expected) == expected


@pytest.mark.parametrize(("value", "expected"), [
    (r'"sample\" value" retry', '"[REDACTED]" retry'),
    ('"unfinished sample', '[REDACTED]'),
])
def test_quoted_password_in_a_diagnostic_message(value, expected):
    redacted = sanitize_support_value(f"password={value}")
    assert redacted == f"password={expected}"
    assert sanitize_support_value(redacted) == redacted


def test_support_sanitizer_fails_closed_when_secret_scrubber_raises(
    monkeypatch,
) -> None:
    from app.core import secrets_manager

    def _raise(_value: str) -> str:
        raise RuntimeError("injected scrubber failure")

    monkeypatch.setattr(secrets_manager, "scrub_message", _raise)
    canary = "".join(("support-", "failure-", "canary"))

    assert sanitize_support_value(f"diagnostic {canary}") == (
        "[REDACTED: secret scrubber unavailable]"
    )
    assert sanitize_support_value({"message": canary, canary: 1}) == {}


def test_support_sanitizer_uses_builtin_path_fallback_when_redactor_raises(
    monkeypatch,
) -> None:
    from app.core import secret_store

    def _raise(_value: str) -> str:
        raise RuntimeError("injected path-redactor failure")

    monkeypatch.setattr(secret_store, "_redact_local_paths", _raise)
    monkeypatch.setenv(
        "LOCALAPPDATA",
        r"C:\Users\FallbackUser\AppData\Local",
    )
    raw_path = r"C:\Users\FallbackUser\AppData\Local\DupeZ\audit.jsonl"

    sanitized = sanitize_support_value({"message": f"read failed at {raw_path}"})

    assert "FallbackUser" not in sanitized["message"]
    assert sanitized["message"] == (
        r"read failed at %LOCALAPPDATA%\DupeZ\audit.jsonl"
    )


def test_support_sanitizer_redacts_sensitive_fields_without_value_heuristics() -> None:
    canary = "".join(("short-", "opaque-", "value"))

    sanitized = sanitize_support_value(
        {"api" + "_key": canary, "nested": {"authorization": canary}}
    )

    assert sanitized["api_key"] == "[REDACTED]"
    assert sanitized["nested"]["authorization"] == "[REDACTED]"


def test_support_sanitizer_redacts_structured_and_numeric_credentials() -> None:
    payload = {
        "accessToken": 241536,
        "APIKey": {"value": "fixture-value", "source": "environment"},
        "credentials": [{"user": "fixture-user", "value": "fixture-record"}],
        "cookies": {"session": "fixture-cookie"},
        "record_count": 7,
        "secret_store": {
            "included": False,
            "reason": "use local diagnostics for key-store health",
        },
    }
    sanitized = sanitize_support_value(payload)
    assert sanitized["accessToken"] == "[REDACTED]"
    assert sanitized["APIKey"] == "[REDACTED]"
    assert sanitized["credentials"] == "[REDACTED]"
    assert sanitized["cookies"] == "[REDACTED]"
    assert sanitized["record_count"] == 7
    assert sanitized["secret_store"] == payload["secret_store"]
    assert sanitize_support_value(sanitized) == sanitized


@pytest.mark.parametrize("path", (
    "C:/Users/DiagnosticFixture/AppData/Local/DupeZ/report.json",
    r"C:\\Users\\DiagnosticFixture\\AppData\\Local\\DupeZ\\report.json",
    r"c:/users\DiagnosticFixture/AppData\Local/DupeZ/report.json",
))
def test_support_sanitizer_redacts_windows_user_path_separator_variants(path: str) -> None:
    sanitized = sanitize_support_value({"message": f"Could not open {path}"})

    assert "DiagnosticFixture" not in sanitized["message"]
    assert "<REDACTED>" in sanitized["message"]
    assert "report.json" in sanitized["message"]


def test_interrupted_support_bundle_write_never_leaves_a_final_file(monkeypatch, tmp_path):
    from app.core import support_bundle

    destination = tmp_path / "review.json"
    monkeypatch.setattr(
        support_bundle, "build_support_bundle", lambda **_kwargs: {"fixture": "safe"},
    )

    def interrupted_fsync(_descriptor):
        raise KeyboardInterrupt("synthetic export interruption")

    monkeypatch.setattr(support_bundle.os, "fsync", interrupted_fsync)
    with pytest.raises(KeyboardInterrupt, match="synthetic export interruption"):
        write_support_bundle(output_path=destination)

    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []


def test_support_bundle_is_not_published_until_flush_succeeds(monkeypatch, tmp_path):
    from app.core import support_bundle

    destination = tmp_path / "review.json"
    monkeypatch.setattr(
        support_bundle, "build_support_bundle", lambda **_kwargs: {"fixture": "safe"},
    )

    def failed_fsync(_descriptor):
        assert not destination.exists(), "final filename exposed before durable write"
        raise OSError("synthetic flush failure")

    monkeypatch.setattr(support_bundle.os, "fsync", failed_fsync)
    with pytest.raises(OSError, match="synthetic flush failure"):
        write_support_bundle(output_path=destination)

    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []


def test_support_bundle_publication_preserves_a_racing_destination(monkeypatch, tmp_path):
    from app.core import support_bundle

    destination = tmp_path / "review.json"
    monkeypatch.setattr(
        support_bundle, "build_support_bundle", lambda **_kwargs: {"fixture": "safe"},
    )
    real_fsync = support_bundle.os.fsync

    def racing_fsync(descriptor):
        real_fsync(descriptor)
        destination.write_text("another writer owns this file", encoding="utf-8")

    monkeypatch.setattr(support_bundle.os, "fsync", racing_fsync)
    with pytest.raises(FileExistsError):
        write_support_bundle(output_path=destination)

    assert destination.read_text(encoding="utf-8") == "another writer owns this file"
    assert list(tmp_path.iterdir()) == [destination]


def test_support_bundle_publication_failure_cleans_its_staging_file(monkeypatch, tmp_path):
    from app.core import support_bundle

    destination = tmp_path / "review.json"
    monkeypatch.setattr(
        support_bundle, "build_support_bundle", lambda **_kwargs: {"fixture": "safe"},
    )

    def failed_publish(_source, _destination):
        raise PermissionError("synthetic publication failure")

    publish_operation = "rename" if support_bundle.os.name == "nt" else "link"
    monkeypatch.setattr(support_bundle.os, publish_operation, failed_publish)
    with pytest.raises(PermissionError, match="synthetic publication failure"):
        write_support_bundle(output_path=destination)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("failure", (OSError, KeyboardInterrupt))
def test_partial_staging_write_never_publishes_json(monkeypatch, tmp_path, failure):
    from app.core import support_bundle

    monkeypatch.setattr(
        support_bundle, "build_support_bundle", lambda **_kwargs: {"fixture": "safe"},
    )
    real_temporary_file = support_bundle.tempfile.NamedTemporaryFile

    def interrupted_file(**kwargs):
        handle = real_temporary_file(**kwargs)
        real_write = handle.write

        def partial_write(text):
            real_write(text[:5])
            handle.flush()
            raise failure("synthetic partial write")

        handle.write = partial_write
        return handle

    monkeypatch.setattr(support_bundle.tempfile, "NamedTemporaryFile", interrupted_file)
    with pytest.raises(failure, match="synthetic partial write"):
        write_support_bundle(output_path=tmp_path / "review.json")

    assert list(tmp_path.iterdir()) == []


def test_concurrent_default_exports_publish_distinct_complete_files(monkeypatch, tmp_path):
    from app.core import support_bundle

    monkeypatch.setattr(
        support_bundle, "build_support_bundle", lambda **_kwargs: {"fixture": "safe"},
    )
    monkeypatch.setattr(support_bundle, "_utc_stamp", lambda _now=None: "20260905T120000Z")
    barrier = threading.Barrier(2, timeout=3.0)
    real_fsync = support_bundle.os.fsync

    def simultaneous_fsync(descriptor):
        real_fsync(descriptor)
        barrier.wait()

    monkeypatch.setattr(support_bundle.os, "fsync", simultaneous_fsync)
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = [
            executor.submit(write_support_bundle, output_dir=tmp_path)
            for _ in range(2)
        ]
        results = [future.result(timeout=5.0) for future in pending]

    assert len({result.path for result in results}) == 2
    for result in results:
        assert json.loads(result.path.read_text(encoding="utf-8")) == result.payload
    assert set(tmp_path.iterdir()) == {result.path for result in results}
