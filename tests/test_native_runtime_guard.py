"""Data-only checks for the managed WinDivert loading boundary."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from app.firewall import native_runtime_guard as guard


@pytest.fixture
def pair(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    root.mkdir()
    contents = {"WinDivert.dll": b"data-only DLL fixture", "WinDivert64.sys": b"data-only driver fixture"}
    pins = {}
    for name, raw in contents.items():
        (root / name).write_bytes(raw)
        pins[name] = (len(raw), hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(guard, "_managed_root", lambda: root)
    monkeypatch.setattr(guard, "MANAGED_PINS", pins)
    return root, contents


def test_compiled_runtime_pins_match_reviewed_binary_provenance():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "packaging/binary-provenance.json").read_bytes())
    assert set(guard.MANAGED_PINS) == {"WinDivert.dll", "WinDivert64.sys"}
    for name, (size, digest) in guard.MANAGED_PINS.items():
        entry, = [row for row in manifest["artifacts"] if row["path"] == "app/firewall/" + name]
        assert (entry["size"], entry["sha256"], entry["version"]) == (size, digest, guard.WINDIVERT_VERSION)


@pytest.mark.skipif(os.name != "nt", reason="Windows data-only managed input verification")
def test_actual_managed_pair_verifies_without_loading_native_payload():
    path = guard._managed_root() / "WinDivert.dll"
    with guard.locked_managed_windivert(path) as selected:
        assert selected == path


def test_managed_path_is_canonical_and_caller_paths_are_not_trusted(pair, tmp_path):
    root, _ = pair
    assert guard._validated_paths(root / "WinDivert.dll") == (root / "WinDivert.dll", root / "WinDivert64.sys")
    with pytest.raises(guard.NativeRuntimeVerificationError, match="absolute"):
        guard._validated_paths("WinDivert.dll")
    with pytest.raises(guard.NativeRuntimeVerificationError, match="managed application"):
        guard._validated_paths(tmp_path / "WinDivert.dll")


@pytest.mark.parametrize("name", ["WinDivert.dll", "WinDivert64.sys"])
def test_missing_and_wrong_size_inputs_fail_before_loading(pair, name):
    root, raw = pair
    (root / name).write_bytes(raw[name] + b"x")
    with pytest.raises(guard.NativeRuntimeVerificationError, match="size"):
        guard._validated_paths(root / "WinDivert.dll")
    (root / name).unlink()
    with pytest.raises(FileNotFoundError):
        guard._validated_paths(root / "WinDivert.dll")


def test_hardlinked_native_input_is_rejected(pair, tmp_path):
    root, _ = pair
    os.link(root / "WinDivert.dll", tmp_path / "alias")
    with pytest.raises(guard.NativeRuntimeVerificationError, match="linked"):
        guard._validated_paths(root / "WinDivert.dll")


def test_reparse_metadata_is_rejected_in_any_ancestor(pair, monkeypatch):
    root, _ = pair
    original = Path.lstat

    def redirected(path):
        value = original(path)
        if path != root:
            return value
        return type("Metadata", (), {"st_mode": value.st_mode, "st_file_attributes": 0x400})()

    monkeypatch.setattr(Path, "lstat", redirected)
    with pytest.raises(guard.NativeRuntimeVerificationError, match="directory"):
        guard._validated_paths(root / "WinDivert.dll")


@pytest.mark.skipif(os.name != "nt", reason="Windows read-sharing boundary")
def test_pair_is_immutable_until_context_exits_and_released_afterwards(pair):
    root, contents = pair
    with guard.locked_managed_windivert(root / "WinDivert.dll") as selected:
        assert selected == root / "WinDivert.dll"
        for name in contents:
            with pytest.raises(PermissionError):
                (root / name).write_bytes(contents[name])
            with pytest.raises(PermissionError):
                (root / name).unlink()
    for name, raw in contents.items():
        (root / name).write_bytes(raw)


@pytest.mark.skipif(os.name != "nt", reason="Windows handle hashing boundary")
@pytest.mark.parametrize("name", ["WinDivert.dll", "WinDivert64.sys"])
def test_same_size_tamper_prevents_consumer_and_releases_pair(pair, name):
    root, contents = pair
    (root / name).write_bytes(b"X" * len(contents[name]))
    entered = False
    with pytest.raises(guard.NativeRuntimeVerificationError, match="bytes differ"):
        with guard.locked_managed_windivert(root / "WinDivert.dll"):
            entered = True
    assert not entered
    for filename, raw in contents.items():
        (root / filename).write_bytes(raw)


@pytest.mark.skipif(os.name != "nt", reason="Windows file-sharing boundary")
def test_existing_driver_writer_rejects_pair_before_consumption(pair):
    root, contents = pair
    with (root / "WinDivert64.sys").open("r+b"):
        with pytest.raises(guard.NativeRuntimeVerificationError, match="cannot be locked"):
            with guard.locked_managed_windivert(root / "WinDivert.dll"):
                pytest.fail("Unverified pair reached its consumer")
    (root / "WinDivert.dll").write_bytes(contents["WinDivert.dll"])


@pytest.mark.skipif(os.name != "nt", reason="Windows handle cleanup boundary")
def test_consumer_exception_releases_both_handles(pair):
    root, contents = pair
    with pytest.raises(RuntimeError, match="consumer failed"):
        with guard.locked_managed_windivert(root / "WinDivert.dll"):
            raise RuntimeError("consumer failed")
    for name, raw in contents.items():
        (root / name).write_bytes(raw)


@pytest.mark.skipif(os.name != "nt", reason="Windows handle origin boundary")
def test_wrong_handle_origin_is_rejected_before_consumer(pair, monkeypatch):
    root, contents = pair
    kernel = guard._kernel32()
    original = kernel.GetFinalPathNameByHandleW

    def redirected(handle, buffer, length, flags):
        result = original(handle, buffer, length, flags)
        buffer.value = str(root / "other.dll")
        return len(buffer.value) if result else 0

    kernel.GetFinalPathNameByHandleW = redirected
    monkeypatch.setattr(guard, "_kernel32", lambda: kernel)
    with pytest.raises(guard.NativeRuntimeVerificationError, match="resolved outside"):
        with guard.locked_managed_windivert(root / "WinDivert.dll"):
            pytest.fail("Unverified origin reached its consumer")
    for name, raw in contents.items():
        (root / name).write_bytes(raw)


@pytest.mark.skipif(os.name != "nt", reason="Windows post-use verification boundary")
def test_post_use_verification_failure_releases_handles(pair, monkeypatch):
    root, contents = pair
    verify, observations = guard._verify_handle, []

    def fail_after_use(*args):
        observations.append(args[2].name)
        if len(observations) == 3:
            raise guard.NativeRuntimeVerificationError("post-use failure")
        return verify(*args)

    monkeypatch.setattr(guard, "_verify_handle", fail_after_use)
    with pytest.raises(guard.NativeRuntimeVerificationError, match="post-use"):
        with guard.locked_managed_windivert(root / "WinDivert.dll"):
            pass
    assert observations == ["WinDivert.dll", "WinDivert64.sys", "WinDivert.dll"]
    for name, raw in contents.items():
        (root / name).write_bytes(raw)
