"""Engineering source delivery binds exact bytes while keeping unresolved gaps."""
import argparse
from contextlib import ExitStack
import copy
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import pytest

from scripts import corresponding_source as source
from scripts import engineering_source_bundle as review


def pin(data):
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def receipt_for(data=b"retained source"):
    return {"schema": review.SCHEMA, "files": [{"path": "archives/source.tar.gz", **pin(data)}],
            **{key: False for key in ("complete_corresponding_source", "native_rebuild_proven", "release_approved",
                                      "distribution_approved", "compat_runtime_tested", "public_delivery_proven")}}


@pytest.fixture
def read_lock(monkeypatch):
    if sys.platform != "win32":
        monkeypatch.setattr(review, "lock", lambda stack, path, expected=None: review.fingerprint(path))


def test_bundle_is_deterministic_and_independently_verified(tmp_path, read_lock):
    path = tmp_path / "source.tar.gz"
    body = b"retained source"
    path.write_bytes(body)
    expected = receipt_for(body)
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    for bundle in (a, b):
        review.write_bundle(bundle, {"archives/source.tar.gz": (path, pin(body))}, {}, expected)
        assert review.verify_bundle(bundle, expected)["all_file_bytes_verified"] is True
    assert a.read_bytes() == b.read_bytes()
    before = a.read_bytes()
    with pytest.raises(source.SourceInputError, match="already exists"):
        review.write_bundle(a, {}, {}, expected)
    assert a.read_bytes() == before


def test_changed_input_cannot_publish(tmp_path):
    path = tmp_path / "source.tar.gz"
    path.write_bytes(b"modified source")
    bundle = tmp_path / "out.zip"
    with pytest.raises(source.SourceInputError, match="changed|grew"):
        review.write_bundle(bundle, {"archives/source.tar.gz": (path, pin(b"retained source"))}, {}, receipt_for())
    assert not bundle.exists()
    assert not list(tmp_path.glob(".engineering-source-*"))


def test_verified_pin_cannot_be_replaced_after_lock_exit(tmp_path, monkeypatch):
    body = b"retained source"
    source_path, bundle = tmp_path / "source", tmp_path / "bundle.zip"
    source_path.write_bytes(body)
    receipt = receipt_for(body)
    review.write_bundle(bundle, {"archives/source.tar.gz": (source_path, pin(body))}, {}, receipt)
    verified_pin = review.fingerprint(bundle)

    def replacing_lock(stack, path, expected=None):
        observed = review.fingerprint(path)
        stack.callback(path.write_bytes, b"unverified replacement after lock release")
        return observed

    monkeypatch.setattr(review, "lock", replacing_lock)
    result = review.verify_bundle(bundle, receipt)
    assert result["bundle"] == verified_pin
    assert result["bundle"] != review.fingerprint(bundle)


def test_case_aliases_are_rejected_in_writer_and_expected_receipt(tmp_path):
    files = {"archives/A.tar.gz": (tmp_path / "source", pin(b"x")), "archives/a.tar.gz": (tmp_path / "source", pin(b"x"))}
    with pytest.raises(source.SourceInputError, match="Case-aliased"):
        review.write_bundle(tmp_path / "out.zip", files, {}, receipt_for())
    expected = receipt_for()
    expected["files"] = [{"path": name, **pin(b"x")} for name in files]
    with pytest.raises(source.SourceInputError, match="duplicate"):
        review.verify_bundle(tmp_path / "absent.zip", expected)


def test_git_transport_overrides_are_validated_and_never_forwarded(monkeypatch):
    monkeypatch.setattr(review.runtime, "_git_environment", lambda: {"SystemRoot": "trusted"})
    injected = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "",
                "GIT_CONFIG_KEY_1": "http.extraHeader", "GIT_CONFIG_VALUE_1": "private fixture"}
    assert review.local_git_environment(injected) == {"SystemRoot": "trusted"}
    for changed in ({**injected, "GIT_CONFIG_KEY_1": "core.worktree"}, {**injected, "GIT_CONFIG_KEY_7": "http.proxy"},
                    {**injected, "GIT_DIR": "elsewhere"}, {**injected, "GIT_CONFIG_COUNT": "-1"}):
        with pytest.raises(source.SourceInputError):
            review.local_git_environment(changed)


def test_checkpoint_recipe_bytes_must_match(monkeypatch, tmp_path):
    path = tmp_path / "recipe.py"
    path.write_bytes(b"reviewed recipe")
    monkeypatch.setattr(review, "git_bytes", lambda arguments, environment: b"reviewed recipe")
    files = {"recipes/scripts/recipe.py": (path, pin(path.read_bytes()))}
    review.verify_checkpoint_files("a" * 40, files, {})
    path.write_bytes(b"modified recipe")
    with pytest.raises(source.SourceInputError, match="differs from application checkpoint"):
        review.verify_checkpoint_files("a" * 40, files, {})


@pytest.mark.parametrize("change", ["content", "missing", "extra", "duplicate", "symlink", "compression", "timestamp", "receipt"])
def test_verification_rejects_changed_envelope_or_bytes(tmp_path, read_lock, change):
    data = b"retained source"
    expected = receipt_for(data)
    path = tmp_path / "mutant.zip"
    with zipfile.ZipFile(path, "w") as archive:
        if change != "missing":
            info = review.zip_info("archives/source.tar.gz")
            if change == "symlink":
                info.external_attr = 0o120777 << 16
            elif change == "compression":
                info.compress_type = zipfile.ZIP_DEFLATED
            elif change == "timestamp":
                info.date_time = (2020, 1, 1, 0, 0, 0)
            archive.writestr(info, b"changed source!" if change == "content" else data)
        if change in {"extra", "duplicate"}:
            with pytest.warns(UserWarning) if change == "duplicate" else ExitStack():
                archive.writestr(review.zip_info("extra" if change == "extra" else "archives/source.tar.gz"), data)
        archive.writestr(review.zip_info("bundle-receipt.json"), b"{}" if change == "receipt" else source.canonical_json(expected))
    with pytest.raises(source.SourceInputError):
        review.verify_bundle(path, expected)


@pytest.mark.parametrize("flag", ["complete_corresponding_source", "native_rebuild_proven", "release_approved",
                                 "distribution_approved", "compat_runtime_tested", "public_delivery_proven"])
def test_readiness_flags_cannot_be_promoted(tmp_path, flag):
    receipt = receipt_for()
    receipt[flag] = True
    with pytest.raises(source.SourceInputError, match="overstates"):
        review.verify_bundle(tmp_path / "absent.zip", receipt)


@pytest.mark.parametrize("path", ["../escape", "/absolute", "C:/private", "file:stream", "NUL", "a/../b"])
def test_archive_destinations_reject_unsafe_names(path):
    with pytest.raises(source.SourceInputError):
        review.zip_info(path)


def test_public_metadata_allows_urls_and_rejects_private_paths():
    review.public_metadata({"url": "https://download.qt.io/source"})
    for value in ("C:/private/file", "D:\\private\\file", "prefix C:\\Users\\private"):
        with pytest.raises(source.SourceInputError):
            review.public_metadata({"nested": [value]})


def layout_args(tmp_path, *, explicit):
    checkout = tmp_path / "checkout" if explicit else tmp_path / "runtime-checkout"
    build_root = checkout / "build/r" if explicit else tmp_path
    profile = checkout / ("build/q" if explicit else "build/qt-profile")
    build_root.mkdir(parents=True, exist_ok=True)
    profile.mkdir(parents=True)
    application = build_root / "DupeZ-v5.8.0-source.zip"
    application.write_bytes(b"pinned later against the adoption receipt")
    return argparse.Namespace(build_root=build_root, checkout=checkout if explicit else None,
                              profile_dir=profile if explicit else None,
                              application_source=application if explicit else None)


@pytest.mark.parametrize("explicit", [False, True])
def test_build_layout_preserves_legacy_and_accepts_confined_short_paths(tmp_path, explicit):
    args = layout_args(tmp_path, explicit=explicit)
    result = review.selected_layout(args)
    assert result["checkout"] == (args.checkout if explicit else tmp_path / "runtime-checkout")
    assert result["profile"] == result["checkout"] / ("build/q" if explicit else "build/qt-profile")
    assert result["application"] == args.application_source


@pytest.mark.parametrize("missing", ["checkout", "profile_dir", "application_source"])
def test_explicit_layout_rejects_incomplete_inputs(tmp_path, missing):
    args = layout_args(tmp_path, explicit=True)
    setattr(args, missing, None)
    with pytest.raises(source.SourceInputError, match="together"):
        review.selected_layout(args)


@pytest.mark.parametrize("escaped", ["build_root", "profile_dir", "application_source"])
def test_explicit_layout_rejects_sibling_inputs(tmp_path, escaped):
    args = layout_args(tmp_path, explicit=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    if escaped == "application_source":
        outside = outside / "DupeZ-v5.8.0-source.zip"
        outside.write_bytes(b"unrelated archive")
    setattr(args, escaped, outside)
    with pytest.raises(source.SourceInputError, match="inside"):
        review.selected_layout(args)


def test_explicit_layout_rejects_a_linked_profile(tmp_path, monkeypatch):
    args = layout_args(tmp_path, explicit=True)
    original = source._is_reparse
    expected = args.profile_dir.stat()
    monkeypatch.setattr(source, "_is_reparse", lambda metadata: metadata == expected or original(metadata))
    with pytest.raises(source.SourceInputError, match="reparse"):
        review.selected_layout(args)


@pytest.mark.parametrize("target,suffix", [
    (review.python_targets.DEFAULT_TARGET, ""), (review.python_targets.CP314_TARGET, "-cp314"),
])
def test_python_target_selects_separate_checkpoint_owned_inputs(target, suffix):
    assert review.target_inputs(target) == {
        "manifest": f"packaging/engineering-source-inputs{suffix}.json",
        "candidate": f"packaging/qt-raster-no-network{suffix}-inputs.json",
        "transitive": f"packaging/native-transitive-source-inputs{suffix}.json",
    }
    with pytest.raises(ValueError, match="Unreviewed"):
        review.target_inputs("windows-cpython-3.15.0-x64")


def target_records(target):
    metadata = review.python_targets.metadata(target)
    return ({"python_target": metadata}, {"python_target": metadata},
            {"additional_components": [{"id": "cpython-runtime", "version": ".".join(
                map(str, review.python_targets.version(target)))}]}, {"python_target": target})


@pytest.mark.parametrize("target", list(review.python_targets.TARGET_VERSIONS))
def test_python_target_agrees_across_all_input_records(target):
    review.validate_python_target(*target_records(target), target)


def test_historical_python_records_can_omit_explicit_default_target():
    _, _, inventory, _ = target_records(review.python_targets.DEFAULT_TARGET)
    review.validate_python_target({}, {}, inventory, {}, review.python_targets.DEFAULT_TARGET)


@pytest.mark.parametrize("changed", ["adoption", "profile", "candidate", "inventory", "duplicate"])
def test_cp314_target_rejects_mixed_or_missing_metadata(changed):
    adoption, profile, inventory, candidate = target_records(review.python_targets.CP314_TARGET)
    if changed == "adoption":
        adoption.clear()
    elif changed == "profile":
        profile["python_target"] = review.python_targets.metadata(review.python_targets.DEFAULT_TARGET)
    elif changed == "candidate":
        candidate.clear()
    elif changed == "inventory":
        inventory["additional_components"][0]["version"] = "3.13.17"
    else:
        inventory["additional_components"] *= 2
    with pytest.raises(source.SourceInputError, match="target"):
        review.validate_python_target(adoption, profile, inventory, candidate, review.python_targets.CP314_TARGET)


@pytest.mark.parametrize("target,abi", [
    (review.python_targets.DEFAULT_TARGET, "313"), (review.python_targets.CP314_TARGET, "314"),
])
def test_frozen_python_target_and_mypyc_mapping_follow_selected_abi(target, abi):
    extension = f"81d243bd2c585b0f4821__mypyc.cp{abi}-win_amd64.pyd"
    rows = [{"destination": f"python{abi}.dll", "origin": "verified-base-python"},
            {"destination": extension, "origin": "locked-build-venv"}]
    review.validate_native_python_target(rows, target)
    assert review.native_component(rows[1], python_target=target) == "charset-normalizer"
    opposite = review.python_targets.CP314_TARGET if abi == "313" else review.python_targets.DEFAULT_TARGET
    with pytest.raises(source.SourceInputError, match="mapping"):
        review.native_component(rows[1], python_target=opposite)


@pytest.mark.parametrize("change", ["core", "origin", "missing", "extra", "nested-core", "nested-extra",
                                   "extension", "free-threaded", "debug", "win32", "arm64"])
def test_cp314_frozen_inventory_rejects_wrong_runtime_or_extension(change):
    rows = [{"destination": "python314.dll", "origin": "verified-base-python"},
            {"destination": "PyQt6/sip.cp314-win_amd64.pyd", "origin": "locked-build-venv"}]
    if change == "core":
        rows[0]["destination"] = "python313.dll"
    elif change == "origin":
        rows[0]["origin"] = "locked-build-venv"
    elif change == "missing":
        rows.pop(0)
    elif change == "extra":
        rows.append({"destination": "python313.dll", "origin": "verified-base-python"})
    elif change == "nested-core":
        rows[0]["destination"] = "other/python314.dll"
    elif change == "nested-extra":
        rows.append({"destination": "other/python313.dll", "origin": "verified-base-python"})
    else:
        names = {"extension": "sip.cp313-win_amd64.pyd", "free-threaded": "sip.cp314t-win_amd64.pyd",
                 "debug": "sip.cp314d-win_amd64.pyd", "win32": "sip.cp314-win32.pyd",
                 "arm64": "sip.cp314-win_arm64.pyd"}
        rows[1]["destination"] = names[change]
    with pytest.raises(source.SourceInputError, match="target"):
        review.validate_native_python_target(rows, review.python_targets.CP314_TARGET)


def test_cp314_frozen_target_allows_stable_abi_dependencies():
    rows = [{"destination": "python314.dll", "origin": "verified-base-python"},
            {"destination": "python3.dll", "origin": "verified-base-python"},
            {"destination": "cryptography/hazmat/bindings/_rust.abi3.pyd", "origin": "locked-build-venv"},
            {"destination": "PyQt6/QtCore.pyd", "origin": "locked-build-venv"}]
    review.validate_native_python_target(rows, review.python_targets.CP314_TARGET)


@pytest.mark.parametrize("name,origin,expected", [
    ("PyQt6/Qt6/bin/Qt6Core.dll", "locked-build-venv", "qtbase-native"),
    ("PyQt6/Qt6/plugins/imageformats/qwebp.dll", "locked-build-venv", "qtimageformats-native"),
    ("PyQt6/Qt6/plugins/iconengines/qsvgicon.dll", "locked-build-venv", "qtsvg-native"),
    ("PyQt6/sip.cp313-win_amd64.pyd", "locked-build-venv", "pyqt6-sip"),
    ("81d243bd2c585b0f4821__mypyc.cp313-win_amd64.pyd", "locked-build-venv", "charset-normalizer"),
    ("numpy.libs/libscipy_openblas.dll", "locked-build-venv", "numpy"),
    ("VCRUNTIME140.dll", "verified-base-python", "runtime-msvc"),
    ("libcrypto-3.dll", "verified-base-python", "cpython-runtime"),
    ("app/firewall/WinDivert64.sys", "managed-native", "windivert"),
])
def test_retained_native_mapping(name, origin, expected):
    assert review.native_component({"destination": name, "origin": origin}) == expected


@pytest.mark.parametrize("name,origin", [
    ("PyQt6/Qt6/bin/Qt6WebEngineCore.dll", "locked-build-venv"),
    ("PyQt6/Qt6/bin/opengl32sw.dll", "locked-build-venv"),
    ("unexpected.dll", "locked-build-venv"), ("unexpected.dll", "managed-native"),
    ("unexpected.dll", "pinned-msvc-redist"), ("unexpected.dll", "unknown-origin"),
])
def test_unmapped_native_files_fail_closed(name, origin):
    with pytest.raises(source.SourceInputError):
        review.native_component({"destination": name, "origin": origin})


@pytest.mark.parametrize("python_target", list(review.python_targets.TARGET_VERSIONS))
def test_engineering_manifest_exactly_covers_profile_and_build_tools(tmp_path, python_target):
    root = Path(__file__).resolve().parents[1]
    inventory = json.loads((root / "packaging/third-party-components.json").read_text(encoding="utf-8"))
    inventory["runtime_components"] = [r for r in inventory["runtime_components"] if r["name"] not in {
        "pyqt6-qt6", "pyqt6-webengine", "pyqt6-webengine-qt6"}]
    for row in inventory["runtime_components"]:
        if row["name"] in {"pyqt6", "pyqt6-sip"}:
            row["version"] = "6.12.1" if row["name"] == "pyqt6" else "13.13.1"
    inventory["additional_components"].extend({"id": name + "-native", "version": "6.12.1"}
                                               for name in ("qtbase", "qtsvg", "qtimageformats", "qttranslations"))
    next(row for row in inventory["additional_components"] if row["id"] == "cpython-runtime")["version"] = ".".join(
        map(str, review.python_targets.version(python_target)))
    paths = review.target_inputs(python_target)
    candidate = json.loads((root / paths["candidate"]).read_text(encoding="utf-8"))
    msvc = json.loads((root / "packaging/msvc-redist-inputs.json").read_text(encoding="utf-8"))
    build_lock = (root / "packaging/requirements-build-locked.txt").read_text(encoding="utf-8")
    effective = review.expected_inventory(inventory, build_lock, candidate, msvc)
    target = tmp_path / "expected.json"
    target.write_bytes(source.canonical_json(effective))
    manifest = source.load_manifest(root / paths["manifest"], target)
    assert len(manifest["components"]) == 48
    assert sum(len(c["artifacts"]) for c in manifest["components"]) == 46
    assert [c["id"] for c in manifest["components"] if not c["artifacts"]] == ["runtime-msvc", "runtime-msvc-numpy"]
    changed = copy.deepcopy(inventory)
    next(c for c in changed["additional_components"] if c["id"] == "pyinstaller-bootloader")["version"] = "1.0"
    with pytest.raises(source.SourceInputError, match="Freezer/source"):
        review.expected_inventory(changed, build_lock, candidate, msvc)
    changed = copy.deepcopy(inventory)
    next(c for c in changed["runtime_components"] if c["name"] == "numpy")["version"] = "2.5.0"
    with pytest.raises(source.SourceInputError, match="NumPy's embedded runtime"):
        review.expected_inventory(changed, build_lock, candidate, msvc)


def test_historical_windivert_role_keeps_current_runtime_separate():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "packaging/engineering-source-inputs.json").read_bytes())
    recipe = (root / "scripts/native_rebuild/build_clumsy.py").read_bytes()
    role = review.historical_windivert_role(manifest, recipe)
    assert role["source_component"] == "historical-windivert-clumsy"
    assert role["version"] == "2.2.0"
    assert role["parent_source_component"] == "clumsy"
    assert role["current_managed_runtime_version"] == "2.2.2"
    assert role["historical_source_used_for_current_runtime_mapping"] is False
    assert role["original_binary_reconstruction_proven"] is False
    assert role["complete_corresponding_source"] is False
    assert role["external_recipe_input"]["path"].endswith("WinDivert-2.2.0-A.zip")
    for name in ("WinDivert.dll", "WinDivert64.sys"):
        assert review.native_component({"destination": "app/firewall/" + name, "origin": "managed-native"}) == "windivert"


@pytest.mark.parametrize("change", ["missing", "version", "status", "sha256", "size", "filename", "url", "current", "recipe", "parent"])
def test_historical_windivert_requires_exact_source_and_recipe_inputs(change):
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "packaging/engineering-source-inputs.json").read_bytes())
    recipe = (root / "scripts/native_rebuild/build_clumsy.py").read_bytes()
    historical = next(row for row in manifest["components"] if row["id"] == "historical-windivert-clumsy")
    if change == "missing":
        manifest["components"].remove(historical)
    elif change == "version":
        historical["version"] = "2.2.2"
    elif change == "status":
        historical["source_status"] = "unresolved"
    elif change in {"sha256", "filename", "url", "size"}:
        historical["artifacts"][0][change] = 1 if change == "size" else "modified"
    elif change == "current":
        next(row for row in manifest["components"] if row["id"] == "windivert")["version"] = "2.2.0"
    elif change == "recipe":
        recipe = recipe.replace(b"WinDivert-2.2.0-A.zip", b"WinDivert-2.2.2-A.zip")
    else:
        next(row for row in manifest["components"] if row["id"] == "clumsy")["artifacts"][0]["sha256"] = "0" * 64
    with pytest.raises(source.SourceInputError, match="WinDivert|Clumsy"):
        review.historical_windivert_role(manifest, recipe)


def test_numpy_microsoft_runtime_is_not_attributed_to_numpy_sources():
    row = {"destination": review.NUMPY_MSVC["destination"], "sha256": review.NUMPY_MSVC["sha256"],
           "origin": "locked-build-venv"}
    assert review.native_component(row) == "runtime-msvc-numpy"
    for changed in ({**row, "sha256": "0" * 64}, {**row, "sha256": None},
                    {**row, "destination": row["destination"].upper()},
                    {**row, "destination": "numpy.libs/msvcp140-other.dll"},
                    {**row, "destination": "numpy.libs/vcruntime140-other.dll"}):
        with pytest.raises(source.SourceInputError, match="Unreviewed NumPy-bundled"):
            review.native_component(changed)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing-read boundary")
def test_input_lock_denies_mutation_until_bundle_reads_complete(tmp_path):
    path = tmp_path / "source.tar.gz"
    path.write_bytes(b"source")
    with ExitStack() as stack:
        assert review.lock(stack, path, pin(b"source")) == pin(b"source")
        assert path.read_bytes() == b"source"
        with pytest.raises(OSError):
            path.write_bytes(b"replace")
        with pytest.raises(OSError):
            path.unlink()
        with pytest.raises(OSError):
            path.rename(tmp_path / "renamed")
    path.write_bytes(b"replace")
    with ExitStack() as stack, pytest.raises(RuntimeError):
        review.lock(stack, path, pin(b"source"))


def source_manifest_for(component, archive):
    return {"schema": source.SCHEMA, "reviewed_on": "2026-11-24", "scope": "third-party-source-inputs",
            "delivery_gaps": ["Native reconstruction remains unproven."], "components": [{
                "id": component, "version": "1.0", "source_status": "upstream-source-pinned",
                "artifacts": [{"filename": archive.name, **pin(archive.read_bytes()),
                               "url": "https://codeload.github.com/python/cpython-source-deps/zip/" + "a" * 40}],
                "evidence_urls": ["https://github.com/python/cpython-source-deps"], "gaps": []}]}


def test_direct_and_transitive_archives_keep_separate_receipts(tmp_path, read_lock):
    manifests = []
    for name in ("interpreter", "transitive"):
        archive = tmp_path / (name + ".zip")
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr("source/LICENSE", name.encode())
        manifests.append(source_manifest_for(name, archive))
    files, inspections = {}, {}
    with ExitStack() as stack:
        direct = review.collect_manifest_sources(stack, [tmp_path], manifests[0], files, inspections)
        transitive = review.collect_manifest_sources(stack, [tmp_path], manifests[1], files, inspections)
    assert {row["filename"] for row in direct["artifacts"]} == {"interpreter.zip"}
    assert {row["filename"] for row in transitive["artifacts"]} == {"transitive.zip"}
    assert set(inspections) == {"interpreter.zip", "transitive.zip"}
    assert set(files) == {"archives/interpreter.zip", "archives/transitive.zip"}
    assert direct["delivery_gaps"] == transitive["delivery_gaps"] == ["Native reconstruction remains unproven."]


@pytest.mark.parametrize("name", ["same.zip", "SAME.zip"])
@pytest.mark.parametrize("existing_in", ["files", "inspections"])
def test_supplemental_archive_cannot_overwrite_prior_collection(tmp_path, name, existing_in):
    archive = tmp_path / name
    archive.write_bytes(b"not inspected when a collision already exists")
    manifest = source_manifest_for("transitive", archive)
    files = {"archives/same.zip": (tmp_path / "original", pin(b"original"))} if existing_in == "files" else {}
    inspections = {"same.zip": {"members": 1}} if existing_in == "inspections" else {}
    before_files, before_inspections = files.copy(), inspections.copy()
    with ExitStack() as stack, pytest.raises(source.SourceInputError, match="collides across manifests"):
        review.collect_manifest_sources(stack, [tmp_path], manifest, files, inspections)
    assert files == before_files and inspections == before_inspections


def test_transitive_archive_is_rehashed_before_collection(tmp_path, read_lock):
    archive = tmp_path / "transitive.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("source/LICENSE", b"original")
    manifest = source_manifest_for("transitive", archive)
    archive.write_bytes(archive.read_bytes().replace(b"original", b"tampered"))
    with ExitStack() as stack, pytest.raises(source.SourceInputError, match="unavailable"):
        review.collect_manifest_sources(stack, [tmp_path], manifest, {}, {})


def test_transitive_versions_must_match_interpreter_build_metadata(tmp_path, monkeypatch, read_lock):
    from scripts import verify_cpython_native_sources as cpython

    archive = tmp_path / "dependency.zip"
    archive.write_bytes(b"source archive placeholder; metadata check does not open it")
    manifest = source_manifest_for("cpython-zlib", archive)
    packaging = tmp_path / "packaging"
    packaging.mkdir()
    (packaging / "native-transitive-source-inputs.json").write_bytes(source.canonical_json(manifest))
    monkeypatch.setattr(review, "ROOT", tmp_path)
    requested_archives = []

    def interpreter_inventory(path):
        requested_archives.append(path)
        return {"runtime_components": [], "additional_components": [{"id": "cpython-zlib", "version": "1.1"}]}

    monkeypatch.setattr(cpython, "expected_inventory", interpreter_inventory)
    interpreter = tmp_path / "Python-pinned.tar.xz"
    with ExitStack() as stack, pytest.raises(source.SourceInputError, match="version"):
        review.cpython_transitive_manifest(stack, interpreter, tmp_path)
    assert requested_archives == [interpreter]


def test_cp314_transitive_manifest_uses_explicit_target_and_separate_path(tmp_path, monkeypatch, read_lock):
    from scripts import verify_cpython_native_sources as cpython

    archive = tmp_path / "dependency.zip"
    archive.write_bytes(b"source archive placeholder; metadata check does not open it")
    manifest = source_manifest_for("cpython-zstd", archive)
    packaging = tmp_path / "packaging"
    packaging.mkdir()
    (packaging / "native-transitive-source-inputs-cp314.json").write_bytes(source.canonical_json(manifest))
    (packaging / "native-transitive-source-inputs.json").write_bytes(b"legacy manifest must not be opened")
    monkeypatch.setattr(review, "ROOT", tmp_path)
    requested = []

    def interpreter_inventory(path, *, python_target):
        requested.append((path, python_target))
        return {"runtime_components": [], "additional_components": [{"id": "cpython-zstd", "version": "1.0"}]}

    monkeypatch.setattr(cpython, "expected_inventory", interpreter_inventory)
    interpreter = tmp_path / "Python-3.14.10.tar.xz"
    with ExitStack() as stack:
        result, expected = review.cpython_transitive_manifest(
            stack, interpreter, tmp_path, python_target=review.python_targets.CP314_TARGET)
    assert result == manifest
    assert expected["additional_components"] == [{"id": "cpython-zstd", "version": "1.0"}]
    assert requested == [(interpreter, review.python_targets.CP314_TARGET)]
