"""The engineering interpreter selection cannot silently widen release support."""
import pytest
from packaging.tags import Tag

from scripts import engineering_python_target as targets
from scripts import verify_requirements_lock as locks


def test_candidate_metadata_does_not_mutate_canonical_release_target():
    original = locks.release_target_metadata()
    candidate = targets.metadata(targets.CP314_TARGET)
    assert candidate["id"] == "windows-cpython-3.14.10-x64"
    assert candidate["pep508_environment"]["python_full_version"] == "3.14.10"
    assert candidate["pep508_environment"]["python_version"] == "3.14"
    assert locks.release_target_metadata() == original
    assert original["id"] == targets.DEFAULT_TARGET


@pytest.mark.parametrize("target", ["windows-cpython-3.14.11-x64", "windows-cpython-3.14.10t-x64", "unknown", None])
def test_unreviewed_targets_are_rejected(target):
    with pytest.raises(ValueError, match="Unreviewed"):
        targets.metadata(target)


def test_candidate_wheel_tags_admit_ordinary_cp314_and_abi3_only():
    tags = targets.wheel_tags(targets.CP314_TARGET)
    assert Tag("cp314", "cp314", "win_amd64") in tags
    assert Tag("cp310", "abi3", "win_amd64") in tags
    assert Tag("py3", "none", "any") in tags
    for incompatible in (Tag("cp313", "cp313", "win_amd64"), Tag("cp314", "cp314t", "win_amd64"),
                         Tag("cp314", "cp314", "win_arm64"), Tag("cp314", "cp314", "win32")):
        assert incompatible not in tags


def test_marker_projection_uses_candidate_identity_and_rejects_host_dependent_markers(tmp_path):
    lock = tmp_path / "lock.txt"
    lock.write_text('new==1 ; python_full_version == "3.14.10" --hash=sha256:' + "a" * 64 + '\n'
                    'old==1 ; python_version == "3.13" --hash=sha256:' + "b" * 64 + '\n')
    assert [row.name for row in targets.parse_lock_entries(lock, targets.CP314_TARGET)] == ["new"]
    assert [row.name for row in targets.parse_lock_entries(lock, targets.DEFAULT_TARGET)] == ["old"]
    lock.write_text('unsafe==1 ; platform_release == "test" --hash=sha256:' + "a" * 64 + '\n')
    with pytest.raises(ValueError, match="undefined"):
        targets.parse_lock_entries(lock, targets.CP314_TARGET)


@pytest.mark.parametrize("change", [None, "patch", "minor", "platform", "bits", "free-threaded", "disabled-gil", "arm64"])
def test_candidate_runtime_requires_exact_ordinary_x64_interpreter(monkeypatch, change):
    monkeypatch.setattr(targets.sys, "version_info", (3, 14, 10))
    monkeypatch.setattr(targets.sys, "platform", "win32")
    monkeypatch.setattr(targets.struct, "calcsize", lambda _fmt: 8)
    monkeypatch.setattr(targets.sysconfig, "get_config_var", lambda _name: 0)
    monkeypatch.setattr(targets.sysconfig, "get_platform", lambda: "win-amd64")
    monkeypatch.setattr(targets.sys, "_is_gil_enabled", lambda: True, raising=False)
    if change == "patch":
        monkeypatch.setattr(targets.sys, "version_info", (3, 14, 9))
    elif change == "minor":
        monkeypatch.setattr(targets.sys, "version_info", (3, 13, 17))
    elif change == "platform":
        monkeypatch.setattr(targets.sys, "platform", "linux")
    elif change == "bits":
        monkeypatch.setattr(targets.struct, "calcsize", lambda _fmt: 4)
    elif change == "free-threaded":
        monkeypatch.setattr(targets.sysconfig, "get_config_var", lambda _name: 1)
    elif change == "disabled-gil":
        monkeypatch.setattr(targets.sys, "_is_gil_enabled", lambda: False)
    elif change == "arm64":
        monkeypatch.setattr(targets.sysconfig, "get_platform", lambda: "win-arm64")
    if change:
        with pytest.raises(ValueError):
            targets.require_runtime(targets.CP314_TARGET)
    else:
        targets.require_runtime(targets.CP314_TARGET)
