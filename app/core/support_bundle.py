"""Redacted local support bundle generation.

The support bundle is deliberately JSON-only and data-light. It captures
diagnostics, privacy inventory metadata, and secret-store health without
including raw logs, account tracker contents, secrets, MAC addresses, or raw
local IPs. The artifact is safe to attach to a bug report after review.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import AddressValueError, IPv6Address
from pathlib import Path
from typing import Any, Dict, Iterable, Optional
from urllib.parse import urlsplit

from app.core.diagnostics import CheckStatus, run_all_checks
from app.core.privacy import build_retention_plan
from app.core.storage_status import build_storage_status
from app.core.updater import CURRENT_VERSION
from app.utils.helpers import mask_ips_in_text, mask_macs_in_text

__all__ = [
    "SupportBundleResult",
    "build_support_bundle",
    "default_support_bundle_path",
    "prepare_support_bundle",
    "sanitized_diagnostic_result",
    "sanitize_support_value",
    "write_support_bundle",
]

_SECRET_STORE_SUMMARY = {
    "included": False,
    "reason": "use local diagnostics for key-store health",
}


@dataclass(frozen=True)
class SupportBundleResult:
    """Generated support bundle payload and optional destination path."""

    payload: Dict[str, Any]
    path: Optional[Path] = None


def _default_data_dir() -> Path:
    from app.core.data_persistence import _resolve_data_directory
    return Path(_resolve_data_directory())


def _utc_stamp(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def default_support_bundle_path(
    *,
    output_dir: Path | str | None = None,
    now: datetime | None = None,
) -> Path:
    """Return a safe per-user default destination for a support bundle."""
    root = Path(output_dir) if output_dir is not None else _default_data_dir()
    return root / f"support-bundle-{_utc_stamp(now)}.json"


_LOCAL_PATH_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)([A-Z]:[\\/]+Users[\\/]+)[^\\/\"'<>|\r\n]+"), r"\1<REDACTED>"),
    (re.compile(r"(/Users/)[^/\"'<>|\r\n]+"), r"\1<REDACTED>"),
    (re.compile(r"(/home/)[^/\"'<>|\r\n]+"), r"\1<REDACTED>"),
)
_BEARER_SECRET_RE = re.compile(
    r"(?i)\b(?P<scheme>bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"
)
_SECRET_HEADER_RE = re.compile(
    r"(?i)(?P<label>\b(?:set-cookie|cookie|authorization)[ \t]*:\s*)[^\r\n]*"
)
_LABELED_SECRET_RE = re.compile(
    r"""(?ix)
    (?P<label>
        (?P<key_quote>["']?)\b
        (?:api[_-]?key|password|passwd|(?:client[_-]?)?secret|credentials?|private[_-]?key|
           auth|authorization|cookies?|(?:(?:access|refresh|session|auth|id)[_-]?)?token)
        \b(?P=key_quote)\s*[:=]\s*
    )
    (?:(?:bearer|basic)[ \t]+)?
    (?:
        (?P<quote>["'])(?:\\[^\r\n]|(?!(?P=quote))[^\\\r\n])*(?P=quote)
        | ["'][^\r\n]*   # A truncated quoted value may still contain spaces.
        | \[REDACTED\]
        | [^\s,;}\]]+
    )
    """
)
_STANDALONE_SECRET_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(
        r"\b[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."
        r"[A-Za-z0-9_-]{10,}\b"
    ),
)
_SENSITIVE_FIELD_RE = re.compile(
    r"(?i)(?:^|[_-])(?:api[_-]?key|password|passwd|secret|token|bearer|"
    r"credentials?|private[_-]?key|auth|authorization|cookies?)(?:$|[_-])"
)
_FIELD_WORD_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _builtin_redact_local_paths(text: str) -> str:
    """Redact common user roots without relying on another app module."""
    redacted = text
    replacements: list[tuple[str, str]] = []
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        replacements.append((local_appdata, "%LOCALAPPDATA%"))
    try:
        replacements.append((str(Path.home()), "~"))
    except Exception:
        pass
    for raw, marker in replacements:
        if not raw:
            continue
        redacted = redacted.replace(raw, marker)
        redacted = redacted.replace(raw.replace("\\", "\\\\"), marker)
        redacted = redacted.replace(raw.replace("\\", "/"), marker)
    for pattern, replacement in _LOCAL_PATH_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _redact_local_paths(text: str) -> str:
    """Redact user-specific filesystem roots from support payload strings."""
    try:
        from app.core.secret_store import _redact_local_paths as redact

        redacted = redact(text)
        if not isinstance(redacted, str):
            raise TypeError("local-path redactor returned a non-string value")
    except Exception:
        redacted = text
    return _builtin_redact_local_paths(redacted)


def _redact_url(value: str) -> str:
    """Remove path/query bearer material from a URL-shaped value."""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if parsed.scheme not in {"http", "https"} or not host:
            return "[REDACTED URL]"
        port = f":{parsed.port}" if parsed.port is not None else ""
    except ValueError:
        return "[REDACTED URL]"
    if ":" in host:
        host = "ipv6-redacted.invalid"
    return f"{parsed.scheme}://{host}{port}/[REDACTED]"


_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_IPV6_TOKEN_RE = re.compile(r"(?<![\w.])[0-9a-f:.]+(?:%[\w.~%-]+)?(?![\w.])", re.IGNORECASE)


def _redact_urls_in_text(value: str) -> str:
    """Redact path/query material from URLs embedded in diagnostics text."""
    return _URL_IN_TEXT_RE.sub(lambda match: _redact_url(match.group(0)), value)


def _redact_ipv6_addresses(value: str) -> str:
    """Mask full IPv6 literals, including device-local scope names."""
    if ":" not in value:
        return value

    def redact(match: re.Match[str]) -> str:
        token = match.group(0)
        text = token.rstrip(".")
        # A colon after an unbracketed address can introduce the next clause.
        candidates = (text, text[:-1]) if text.endswith(":") else (text,)
        for candidate in candidates:
            address = candidate.partition("%")[0]
            if address.count(":") < 2:
                break
            try:
                IPv6Address(address)
            except AddressValueError:
                continue
            return "IPv6-redacted" + token[len(candidate):]
        return token

    return _IPV6_TOKEN_RE.sub(redact, value)


def _redact_labeled_secret(match: re.Match[str]) -> str:
    quote = match.group("quote") or ""
    return f"{match.group('label')}{quote}[REDACTED]{quote}"


def _builtin_scrub_secrets(text: str) -> str:
    """Apply dependency-free redaction for common credential shapes."""
    # A header can contain several values separated by spaces or semicolons.
    scrubbed = _SECRET_HEADER_RE.sub(r"\g<label>[REDACTED]", text)
    scrubbed = _BEARER_SECRET_RE.sub(
        lambda match: f"{match.group('scheme')} [REDACTED]",
        scrubbed,
    )
    scrubbed = _LABELED_SECRET_RE.sub(_redact_labeled_secret, scrubbed)
    for pattern in _STANDALONE_SECRET_RES:
        scrubbed = pattern.sub("[REDACTED]", scrubbed)
    return scrubbed


def _scrub_secrets(text: str) -> str:
    """Scrub known secrets, failing closed if that registry is unavailable."""
    try:
        from app.core.secrets_manager import scrub_message

        scrubbed = scrub_message(text)
        if not isinstance(scrubbed, str):
            raise TypeError("secret scrubber returned a non-string value")
    except Exception:
        # The external scrubber is the only component that knows arbitrary
        # registered values. No regex fallback can prove such a string safe,
        # so discard the whole field when that registry cannot be consulted.
        return "[REDACTED: secret scrubber unavailable]"
    return _builtin_scrub_secrets(scrubbed)


def _sanitize(value: Any, *, field_name: str = "") -> Any:
    """Redact credential fields and recursively scrub other strings."""
    lowered = _FIELD_WORD_BOUNDARY_RE.sub("_", field_name).lower().replace(" ", "_")
    if _SENSITIVE_FIELD_RE.search(lowered):
        if lowered == "secret_store" and value == _SECRET_STORE_SUMMARY:
            return dict(_SECRET_STORE_SUMMARY)
        return "[REDACTED]"
    if isinstance(value, str):
        value = _scrub_secrets(value)
        if lowered in {"url", "webhook_url", "endpoint_url"}:
            value = _redact_url(value)
        else:
            value = _redact_urls_in_text(value)
        value = _redact_local_paths(value)
        value = _redact_ipv6_addresses(value)
        value = mask_ips_in_text(value)
        value = mask_macs_in_text(value)
        return value
    if isinstance(value, dict):
        sanitized = {}
        for key, item in value.items():
            name = str(key)
            # Omit unsafe names so different keys cannot collide after redaction.
            if _sanitize(name) == name:
                sanitized[name] = _sanitize(item, field_name=name)
        return sanitized
    if isinstance(value, list):
        return [_sanitize(v, field_name=field_name) for v in value]
    if isinstance(value, tuple):
        return [_sanitize(v, field_name=field_name) for v in value]
    return value


def sanitize_support_value(value: Any) -> Any:
    """Public wrapper for support-safe redaction of arbitrary values."""
    return _sanitize(value)


def sanitized_diagnostic_result(result: Any) -> Dict[str, Any]:
    """Share the same redacted check fields between CLI and support exports."""
    return {
        "name": _sanitize(result.name),
        "status": _sanitize(result.status),
        "message": _sanitize(result.message),
        "fix_hint": _sanitize(result.fix_hint),
        "fix_command": _sanitize(result.fix_command),
    }


def build_support_bundle(
    *,
    include_account_data: bool = False,
    include_file_list: bool = False,
    data_dir: Path | str | None = None,
    diagnostic_results: Iterable[Any] | None = None,
) -> Dict[str, Any]:
    """Build a redacted support bundle payload."""
    diagnostics = (
        list(diagnostic_results)
        if diagnostic_results is not None
        else run_all_checks()
    )
    retention_plan = build_retention_plan(
        data_dir=data_dir,
        include_account_data=include_account_data,
    )
    privacy_items = retention_plan.items
    diagnostic_summary = {
        "pass": sum(1 for item in diagnostics if item.status == CheckStatus.PASS),
        "warn": sum(1 for item in diagnostics if item.status == CheckStatus.WARN),
        "fail": sum(1 for item in diagnostics if item.status == CheckStatus.FAIL),
    }
    privacy_summary: Dict[str, int] = {}
    for item in privacy_items:
        privacy_summary[item.category] = privacy_summary.get(item.category, 0) + 1
    retention_summary: Dict[str, int] = {}
    for item in retention_plan.eligible:
        retention_summary[item.category] = retention_summary.get(item.category, 0) + 1

    payload = {
        "schema": "dupez.support_bundle.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "product": {
            "name": "DupeZ",
            "version": CURRENT_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "platform": platform.system() or sys.platform,
        },
        "diagnostics": {
            "summary": diagnostic_summary,
            "results": [sanitized_diagnostic_result(item) for item in diagnostics],
        },
        "secret_store": dict(_SECRET_STORE_SUMMARY),
        "storage": build_storage_status(include_paths=False),
        "privacy_inventory": {
            "include_account_data": include_account_data,
            "include_file_list": include_file_list,
            "total_files": len(privacy_items),
            "total_bytes": retention_plan.total_bytes,
            "by_category": privacy_summary,
            "omitted_items": 0 if include_file_list else len(privacy_items),
            "items": [
                {
                    "rel_path": item.rel_path,
                    "category": item.category,
                    "size_bytes": item.size_bytes,
                    "reason": item.reason,
                }
                for item in privacy_items
            ] if include_file_list else [],
        },
        "retention": {
            "rules_days": retention_plan.rules,
            "eligible_files": len(retention_plan.eligible),
            "eligible_bytes": retention_plan.eligible_bytes,
            "eligible_by_category": retention_summary,
        },
    }
    return _sanitize(payload)


def prepare_support_bundle(
    payload: Dict[str, Any], *, ensure_ascii: bool = True,
) -> tuple[Dict[str, Any], str]:
    """Validate and render redacted JSON before touching the destination."""
    safe_payload = sanitize_support_value(payload)
    if not isinstance(safe_payload, dict):
        raise TypeError("support bundle payload must be an object")
    if not safe_payload:
        raise ValueError("Support bundle contains no exportable fields after redaction")
    rendered = json.dumps(
        safe_payload, indent=2, sort_keys=True, ensure_ascii=ensure_ascii, allow_nan=False,
    )
    return safe_payload, rendered


def write_support_bundle(
    *,
    output_dir: Path | str | None = None,
    include_account_data: bool = False,
    include_file_list: bool = False,
    data_dir: Path | str | None = None,
    diagnostic_results: Iterable[Any] | None = None,
    output_path: Path | str | None = None,
) -> SupportBundleResult:
    """Publish complete, flushed JSON without overwriting existing files."""
    if output_dir is not None and output_path is not None:
        raise ValueError("choose either output_dir or output_path, not both")
    payload = build_support_bundle(
        include_account_data=include_account_data,
        include_file_list=include_file_list,
        data_dir=data_dir,
        diagnostic_results=diagnostic_results,
    )
    explicit_path = output_path is not None
    path = (
        Path(output_path)
        if explicit_path
        else default_support_bundle_path(output_dir=output_dir)
    )
    if not path.name or path.name in {".", ".."}:
        raise ValueError("support bundle destination must name a file")
    if path.suffix.lower() != ".json":
        path = path.with_name(path.name + ".json")
    safe_payload, rendered = prepare_support_bundle(payload)
    root = path.parent
    root.mkdir(parents=True, exist_ok=True)

    candidates = [path]
    if not explicit_path:
        candidates.extend(
            path.with_name(f"{path.stem}-{index:02d}{path.suffix}")
            for index in range(1, 100)
        )
    temporary_path = None
    try:
        # A crash during serialization or flushing must not leave a final
        # support-bundle filename containing an incomplete document.
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=root,
            prefix=".support-bundle-", suffix=".tmp", delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())

        for candidate in candidates:
            try:
                if os.name == "nt":
                    # Windows rename refuses an existing destination, and
                    # works on filesystems without hard-link support.
                    os.rename(temporary_path, candidate)
                else:
                    # POSIX rename overwrites; linking a completed file keeps
                    # publication exclusive even when another writer races.
                    os.link(temporary_path, candidate)
                return SupportBundleResult(payload=safe_payload, path=candidate)
            except FileExistsError:
                if explicit_path:
                    raise
        raise FileExistsError("no unused support bundle filename is available")
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                # Cleanup cannot invalidate a completed publication or hide
                # the original failure. An orphan remains a .tmp, not JSON.
                pass
