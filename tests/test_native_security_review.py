"""Neither a clean PyPI scan nor a new target label clears native findings."""
from scripts import native_security_review as review
from scripts import release_preflight, release_readiness


def test_retained_interpreter_has_an_explicit_security_blocker():
    errors = review.release_errors()
    assert len(errors) == 1
    assert "3.13.17" in errors[0]
    assert "CVE-2026-115557" in errors[0]


def test_target_string_change_requires_new_review(monkeypatch):
    monkeypatch.setattr(review.verify_requirements_lock, "RELEASE_TARGET_ID",
                        "windows-cpython-3.13.18-x64")
    assert "review is missing" in review.release_errors()[0]


def test_readiness_surfaces_native_blocker_without_distribution_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(release_readiness, "ROOT", tmp_path)
    monkeypatch.setattr(release_preflight, "check_source", lambda _v: [])
    monkeypatch.setattr(release_preflight, "_check_license_policy", lambda **_kw: ([], []))
    report = release_readiness.collect_readiness("5.8.0")
    check = next(item for item in report["checks"] if item["id"] == "native-interpreter-security")
    assert check["state"] == "blocked"
    assert "3.13.18" in check["detail"]
    assert report["release_authorized"] is False


def test_distribution_gate_preserves_native_blocker(tmp_path, monkeypatch):
    (tmp_path / "requirements-locked.txt").write_bytes(
        (release_preflight.ROOT / "requirements-locked.txt").read_bytes()
    )
    monkeypatch.setattr(release_preflight, "ROOT", tmp_path)
    monkeypatch.setattr(review, "release_errors", lambda: ["synthetic native blocker"])
    # Missing distribution artifacts remain failures too; no fixture can grant
    # publication by bypassing the canonical artifact validators.
    assert "synthetic native blocker" in release_preflight.check_dist("5.8.0", allow_unsigned=True)
