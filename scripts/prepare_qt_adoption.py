#!/usr/bin/env python3
"""Prepare an offline, engineering-only Windows Qt adoption profile.

The profile is separate from canonical production locks and distribution gates.
Its wheel remains the real self-contained PyQt6 distribution; no synthetic Qt
dist-info or native-library overlay is created. Optional environment installation
uses only a complete hash-verified wheelhouse and never starts Qt or DupeZ.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packaging.utils import canonicalize_name, parse_wheel_filename

from scripts import engineering_python_target as python_targets
from scripts import license_payload, msvc_runtime_stage, prepare_qt_candidate as candidate, sbom
from scripts.verify_requirements_lock import LockedEntry, parse_release_lock_entries

REMOVED = frozenset({"pyqt6-qt6", "pyqt6-webengine", "pyqt6-webengine-qt6"})
SOURCE_IDS = ("qtbase-source", "qtsvg-source", "qtimageformats-source", "qttranslations-source")
MAX_DOCUMENT = 2 * 1024 * 1024
MAX_DOCUMENT_TOTAL = 16 * 1024 * 1024
MAX_SOURCE_TOTAL = 2 * 1024 * 1024 * 1024
MAX_MEMBERS = 100000
HASH = re.compile(r"[a-f0-9]{64}\Z")
LIMITATIONS = [
    "Engineering profile only; no release, distribution, or source-delivery approval.",
    "Qt 6.11.3 is not a complete security remediation; current QtNetwork advisory and native-source gaps remain open.",
    "Qt source archive notices are reproduced conservatively, including modules/files not necessarily linked into retained binaries.",
    "Source notice collection does not prove exact native compilation or complete corresponding-source delivery.",
    "Upstream SPDX/license identifiers are reproduced records, not an owner licensing determination.",
]


def profile_limitations(profile: str, manifest: dict | None = None) -> list[str]:
    limitations = list(LIMITATIONS)
    if profile == candidate.NO_NETWORK_PROFILE:
        limitations[1] = ("The affected QtNetwork payload is excluded, not patched; upstream Qt 6.11.3 "
                          "and source-development environments remain affected. Other native/source gaps remain open.")
    if manifest is not None and candidate.is_coordinated_manifest(manifest):
        limitations[1] = ("Qt 6.12.1 is the reviewed upstream candidate; QtNetwork remains excluded. "
                          "Canonical source-development locks are unchanged. Native/source and release gaps remain open.")
    if manifest is not None and manifest.get("schema") == candidate.CP314_SCHEMA:
        limitations.append("CPython 3.14.10 is an isolated engineering target; its native source mapping, "
                           "rebuild equivalence and release adoption remain unproven. Historical CPython 3.13 evidence is not reused.")
    return limitations


def sha256(path: Path) -> str:
    candidate.ordinary_path(path, file=True)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def input_pin(path: Path) -> dict:
    candidate.ordinary_path(path, file=True)
    with path.open("rb") as stream:
        metadata = os.fstat(stream.fileno())
        return {"size": metadata.st_size, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}


def verify_unchanged_inputs(pins: dict[Path, dict]) -> None:
    """Do not label consumed bytes using a later or stale input identity."""
    for path, pin in pins.items():
        try:
            candidate.verified(path, pin)
        except (OSError, ValueError) as error:
            raise ValueError(f"Engineering input changed during preparation: {path.name}") from error


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def effective_runtime(entries: list[LockedEntry], version: str, wheel_hash: str,
                      *, manifest: dict | None = None) -> list[LockedEntry]:
    if not HASH.fullmatch(wheel_hash):
        raise ValueError("Invalid independent wheel SHA256")
    by_name = {entry.name: entry for entry in entries}
    if not REMOVED <= by_name.keys() or by_name.get("pyqt6") is None:
        raise ValueError("Canonical runtime Qt distribution set changed")
    if manifest is not None and candidate.is_coordinated_manifest(manifest):
        sip = candidate.coordinated_runtime(manifest)
        if version != manifest["binding_version"] or "pyqt6-sip" not in by_name:
            raise ValueError("Coordinated runtime lacks binding/SIP identities")
        overrides = {"pyqt6": (version, wheel_hash), "pyqt6-sip": (sip["version"], sip["sha256"])}
        return [replace(entry, version=overrides[entry.name][0], hashes=(overrides[entry.name][1],))
                if entry.name in overrides else entry for entry in entries if entry.name not in REMOVED]
    if by_name["pyqt6"].version != version:
        raise ValueError("Candidate binding version differs from the reviewed runtime")
    return [replace(entry, hashes=(wheel_hash,)) if entry.name == "pyqt6" else entry
            for entry in entries if entry.name not in REMOVED]


def write_lock(path: Path, entries: list[LockedEntry]) -> None:
    lines = ["# Generated engineering profile; canonical production lock remains unchanged."]
    for entry in entries:
        marker = f" ; {entry.marker}" if entry.marker else ""
        hashes = " ".join(f"--hash=sha256:{value}" for value in entry.hashes)
        lines.append(f"{entry.name}=={entry.version}{marker} {hashes}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def collect_source_notices(archive_path: Path, output: Path, component_id: str) -> list[dict]:
    """Copy selected ordinary source documents, never extract archive paths."""
    records, seen = [], set()
    total, document_total, count = 0, 0, 0
    with tarfile.open(archive_path, "r|xz") as archive:
        for member in archive:
            count += 1
            candidate.safe_member(member.name)
            if count > MAX_MEMBERS:
                raise ValueError("Too many source archive members")
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("Special source archive member")
            total += member.size
            if total > MAX_SOURCE_TOTAL:
                raise ValueError("Oversized source archive")
            name = Path(member.name).name
            selected = (member.name.startswith("LICENSES/") or name == "REUSE.toml"
                        or name == "qt_attribution.json"
                        or bool(re.fullmatch(r"(?:LICENSE|LICENCE|COPYING|COPYRIGHT|NOTICE)(?:[.-].*)?", name, re.I)))
            if not selected:
                continue
            if member.name.casefold() in seen or not 0 < member.size <= MAX_DOCUMENT:
                raise ValueError("Duplicate or oversized source notice")
            seen.add(member.name.casefold())
            document_total += member.size
            if document_total > MAX_DOCUMENT_TOTAL:
                raise ValueError("Oversized source notice set")
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError("Unreadable source notice")
            body = stream.read(MAX_DOCUMENT + 1)
            if len(body) != member.size:
                raise ValueError("Truncated source notice")
            license_payload._normalize_text(body, label=member.name)
            relative = f"packaging/licenses/{component_id}/{member.name}"
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as target:
                target.write(body)
            records.append({"path": relative, "archive_member": member.name,
                            "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)})
    if not any("/LICENSES/" in row["path"] for row in records):
        raise ValueError("Source archive lacks its reviewed LICENSES namespace")
    return sorted(records, key=lambda row: row["path"])


def copy_inventory_documents(inventory: dict, source: Path, output: Path) -> None:
    paths = {"LICENSE.txt"}
    for component in inventory["runtime_components"]:
        paths.update(component["fallback_files"])
        paths.update(component["supplemental_files"])
    for component in inventory["additional_components"]:
        paths.update(component["supplemental_files"])
        if component["source"]["type"] == "repository-files":
            paths.update(component["source"]["paths"])
    for relative in sorted(paths):
        candidate.safe_member(relative)
        original = candidate.ordinary_path(source / relative, file=True)
        if original.stat().st_size > MAX_DOCUMENT:
            raise ValueError("Oversized repository notice")
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as target:
            target.write(original.read_bytes())


def stage_wheels(entries: list[LockedEntry], caches: list[Path], wheelhouse: Path,
                 python_target: str = python_targets.DEFAULT_TARGET) -> tuple[list[dict], list[str]]:
    """Admit one compatible, hash-locked wheel per distribution; never resolve online."""
    expected = {}
    for entry in entries:
        if entry.name in expected and entry != expected[entry.name]:
            prior = expected[entry.name]
            if (entry.version, entry.hashes) != (prior.version, prior.hashes):
                raise ValueError(f"Conflicting runtime/build locks for {entry.name}")
        expected[entry.name] = entry
    tags = python_targets.wheel_tags(python_target)
    staged = {}
    for directory in [wheelhouse, *caches]:
        candidate.ordinary_path(directory)
        for path in sorted(directory.glob("*.whl")):
            name, version, _, wheel_tags = parse_wheel_filename(path.name)
            name = canonicalize_name(name)
            entry = expected.get(name)
            if entry is None or name in staged or str(version) != entry.version or not tags & wheel_tags:
                continue
            checksum = sha256(path)
            if checksum not in entry.hashes:
                continue
            candidate.inspect_wheel(path)
            destination = wheelhouse / path.name
            if path != destination:
                with destination.open("xb") as target, path.open("rb") as source:
                    shutil.copyfileobj(source, target)
                if sha256(destination) != checksum:
                    raise ValueError("Wheel changed during staging")
            staged[name] = {"name": name, "version": str(version), "filename": path.name,
                            "sha256": checksum, "size": destination.stat().st_size}
    return [staged[name] for name in sorted(staged)], sorted(set(expected) - staged.keys())


def profile_sbom(entries: list[LockedEntry], manifest: dict, wheel_hash: str, product_version: str,
                 *, msvc_manifest: dict | None = None,
                 python_target: str = python_targets.DEFAULT_TARGET) -> dict:
    result = sbom.build_sbom(entries, product_version=product_version)
    for prop in result["metadata"]["properties"]:
        if prop["name"] == sbom.RELEASE_TARGET_PROPERTY:
            prop["value"] = json.dumps(python_targets.metadata(python_target), sort_keys=True, separators=(",", ":"))
    result["metadata"]["properties"].append({"name": "dupez:engineering-only", "value": "true"})
    result["metadata"]["properties"].append({"name": "dupez:qt-profile", "value": manifest["profile"]})
    if manifest["profile"] == candidate.NO_NETWORK_PROFILE:
        result["metadata"]["properties"].append({"name": "dupez:qt-network-payload", "value": "excluded" if
            candidate.is_coordinated_manifest(manifest) else "excluded-not-patched"})
    for component in result["components"]:
        if component["name"] == "pyqt6":
            component["externalReferences"] = [{"type": "build-meta", "url": "https://github.com/GrihmLord/DupeZ"}]
            component.setdefault("properties", []).extend([
                {"name": "dupez:distribution-origin", "value": "locally-derived-self-contained-wheel"},
                {"name": "dupez:derived-wheel-sha256", "value": wheel_hash},
                {"name": "dupez:bundled-qt-version", "value": manifest["qt_version"]},
            ])
    for source_id in SOURCE_IDS:
        name = source_id.removesuffix("-source")
        result["components"].append({"type": "library", "name": name, "version": manifest["qt_version"],
            "bom-ref": f"pkg:generic/qt/{name}@{manifest['qt_version']}",
            "purl": f"pkg:generic/qt/{name}@{manifest['qt_version']}",
            "properties": [{"name": "dupez:scope", "value": "source module for bundled native payload; transitive inventory incomplete"}]})
    if msvc_manifest is not None:
        for binary in msvc_manifest["binaries"]:
            result["components"].append({
                "type": "file", "name": binary["name"], "version": msvc_manifest["package"]["version"],
                "bom-ref": "file:msvc-redist/" + binary["name"],
                "hashes": [{"alg": "SHA-256", "content": binary["sha256"]}],
                "externalReferences": [{"type": "distribution", "url": msvc_manifest["package"]["url"]}],
                "properties": [
                    {"name": "dupez:upstream-package-sha256", "value": msvc_manifest["package"]["sha256"]},
                    {"name": "dupez:redistribution-basis", "value": "unresolved-owner-entitlement-and-applicable-terms"},
                    {"name": "dupez:license-context", "value": msvc_manifest["license_reference"]["redistribution_list"]},
                ],
            })
    return result


def install_environment(output: Path, product_version: str,
                        python_target: str = python_targets.DEFAULT_TARGET) -> dict:
    python_targets.require_runtime(python_target)
    environment = candidate.child_environment(output / "private")
    build = output / "build-venv"
    log = output / "install.log"
    commands = [
        [sys.executable, "-I", "-m", "venv", str(build)],
        [str(build / "Scripts/python.exe"), "-I", "-m", "pip", "install", "--no-index", "--no-cache-dir",
         "--only-binary=:all:", "--require-hashes", "--find-links", str(output / "wheelhouse"),
         "-r", str(output / "requirements-locked.txt"), "-r", str(output / "packaging/requirements-build-locked.txt")],
        [str(build / "Scripts/python.exe"), "-I", "-m", "pip", "check"],
    ]
    metadata_check = """import hashlib, importlib.metadata as m, json, pathlib, sys, zipfile
root=pathlib.Path(sys.argv[1]); records=json.loads((root/'engineering-profile.json').read_text())
names={d.metadata['Name'].lower().replace('_','-') for d in m.distributions() if d.metadata['Name'].lower().startswith('pyqt6')}
if names != {'pyqt6','pyqt6-sip'}: raise RuntimeError('Unexpected Qt distribution identities')
wheel=root/records['candidate_wheel']['path']; dist=m.distribution('PyQt6')
with zipfile.ZipFile(wheel) as archive:
 for name in archive.namelist():
  if name.endswith('/') or name.endswith('.dist-info/RECORD'): continue
  if archive.read(name) != pathlib.Path(dist.locate_file(name)).read_bytes(): raise RuntimeError('Installed candidate payload differs')
if 'sip_runtime_input' in records:
 sip=records['sip_runtime_input']; sip_dist=m.distribution('PyQt6-sip'); sip_wheel=root/'wheelhouse'/sip['filename']
 if sip_dist.version != sip['version']: raise RuntimeError('Installed SIP version differs')
 if hashlib.sha256(sip_wheel.read_bytes()).hexdigest()!=sip['sha256']: raise RuntimeError('Staged SIP wheel differs')
 with zipfile.ZipFile(sip_wheel) as archive:
  for name in archive.namelist():
   if name.endswith('/') or name.endswith('.dist-info/RECORD'): continue
   if archive.read(name) != pathlib.Path(sip_dist.locate_file(name)).read_bytes(): raise RuntimeError('Installed SIP payload differs')
 print('Installed pinned SIP wheel payload verified')
print('Installed real PyQt6 metadata and wheel payload verified')
"""
    commands.append([str(build / "Scripts/python.exe"), "-I", "-c", metadata_check, str(output)])
    notices = """import pathlib,sys
sys.path.insert(0,sys.argv[1])
from scripts.license_payload import build_license_payload,validate_license_payload
root=pathlib.Path(sys.argv[2]); dist=root/'notices'
payload=build_license_payload(root=root,dist=dist,product_version=sys.argv[3])
errors=validate_license_payload(root=root,dist=dist,expected_version=sys.argv[3])
if errors: raise RuntimeError('; '.join(errors))
print('Engineering notice payload verified:',len(payload['documents']),'documents')
"""
    commands.append([str(build / "Scripts/python.exe"), "-I", "-c", notices, str(ROOT), str(output), product_version])
    with log.open("xb") as target:
        for command in commands:
            subprocess.run(command, cwd=output, env=environment, stdout=target, stderr=subprocess.STDOUT,
                           check=True, timeout=600)
    result = {"build_venv": "build-venv", "pip_check": "passed", "installed_wheel_payload": "verified",
              "notice_payload": "verified", "log_sha256": sha256(log)}
    if python_target == python_targets.CP314_TARGET:
        result["python_target"] = python_targets.metadata(python_target)
    return result


def prepare(candidate_root: Path, expected_wheel_hash: str, output: Path, caches: list[Path],
            *, install: bool = False, product_version: str = "5.8.0", profile: str = "frozen-raster",
            msvc_redist_root: Path | None = None, python_target: str = python_targets.DEFAULT_TARGET) -> dict:
    if profile not in {"frozen-raster", candidate.NO_NETWORK_PROFILE}:
        raise ValueError("Unreviewed engineering Qt profile")
    python_targets.version(python_target)
    if python_target == python_targets.CP314_TARGET and profile != candidate.NO_NETWORK_PROFILE:
        raise ValueError("The CPython 3.14 engineering target requires the QtNetwork-free profile")
    candidate_root = candidate.ordinary_path(candidate_root)
    output = candidate.ordinary_path(output, missing=True)
    if not output.is_relative_to(ROOT / "build") or output.exists():
        raise ValueError("Output must be a new directory under repository build/")
    if not HASH.fullmatch(expected_wheel_hash):
        raise ValueError("Invalid independent wheel SHA256")
    if not re.fullmatch(r"\d+\.\d+\.\d+", product_version):
        raise ValueError("Invalid engineering product version")
    manifest_path = ROOT / "packaging" / ("qt-raster-no-network-inputs.json" if profile == candidate.NO_NETWORK_PROFILE
                                        else "qt-raster-inputs.json")
    if python_target == python_targets.CP314_TARGET:
        manifest_path = ROOT / "packaging/qt-raster-no-network-cp314-inputs.json"
    manifest, manifest_hash = candidate.load_manifest_snapshot(manifest_path)
    receipt_path = candidate.ordinary_path(candidate_root / "preparation-receipt.json", file=True)
    if receipt_path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Oversized preparation receipt")
    receipt_bytes = receipt_path.read_bytes()
    receipt_hash = hashlib.sha256(receipt_bytes).hexdigest()
    receipt = json.loads(receipt_bytes)
    manifest_schema = manifest.get("schema", candidate.PROFILE_SCHEMAS[profile])
    expected_receipt_schema = manifest_schema.replace("inputs", "preparation")
    if (manifest.get("profile") != profile or receipt.get("profile") != profile
            or receipt.get("schema") != expected_receipt_schema
            or receipt.get("status") != "candidate-wheel-prepared" or receipt.get("manifest_sha256") != manifest_hash
            or receipt.get("wheel", {}).get("sha256") != expected_wheel_hash
            or candidate.manifest_python_target(manifest) != python_target
            or (python_target == python_targets.CP314_TARGET
                and receipt.get("python_target") != python_targets.metadata(python_target))):
        raise ValueError("Unreviewed frozen raster preparation receipt")
    if profile == candidate.NO_NETWORK_PROFILE:
        if msvc_redist_root is None:
            raise ValueError("The QtNetwork-free profile requires --msvc-redist-root with verified package inputs")
        msvc_redist_root = candidate.ordinary_path(msvc_redist_root)
    elif msvc_redist_root is not None:
        raise ValueError("Private Microsoft runtime staging requires the QtNetwork-free profile")
    candidate.safe_member(receipt["wheel"]["path"])
    wheel = candidate.ordinary_path(candidate_root / receipt["wheel"]["path"], file=True)
    if sha256(wheel) != expected_wheel_hash:
        raise ValueError("Candidate wheel differs from independent expected digest")
    candidate.validate_candidate_wheel(wheel, manifest)
    runtime_path = ROOT / "requirements-locked.txt"
    build_path = ROOT / "packaging/requirements-build-locked.txt"
    inventory_path = ROOT / "packaging/third-party-components.json"
    base_pins = {path: input_pin(path) for path in (runtime_path, build_path, inventory_path, ROOT / "LICENSE.txt")}
    input_pins = {
        **base_pins,
        manifest_path: {"size": manifest_path.stat().st_size, "sha256": manifest_hash},
        receipt_path: {"size": len(receipt_bytes), "sha256": receipt_hash},
        wheel: {"size": wheel.stat().st_size, "sha256": expected_wheel_hash},
    }
    msvc_manifest = None
    if profile == candidate.NO_NETWORK_PROFILE:
        msvc_path = ROOT / "packaging/msvc-redist-inputs.json"
        input_pins[msvc_path] = input_pin(msvc_path)
        msvc_manifest = json.loads(msvc_path.read_bytes(), object_pairs_hook=candidate._unique_object)
        if (msvc_manifest.get("schema") != "dupez.msvc-redist-inputs.v1"
                or msvc_manifest.get("distribution_approved") is not False
                or msvc_manifest.get("release_approved") is not False):
            raise ValueError("Unreviewed Microsoft runtime source mapping")
    canonical_runtime = parse_release_lock_entries(runtime_path)
    selected_runtime = python_targets.parse_lock_entries(runtime_path, python_target)
    runtime = effective_runtime(selected_runtime, manifest["binding_version"], expected_wheel_hash, manifest=manifest)
    build_entries = python_targets.parse_lock_entries(build_path, python_target)
    inventory = json.loads(inventory_path.read_bytes())
    if {row["name"]: row["version"] for row in inventory["runtime_components"]} != {
            entry.name: entry.version for entry in canonical_runtime}:
        raise ValueError("Canonical inventory differs from runtime lock")
    inventory["runtime_components"] = [row for row in inventory["runtime_components"] if row["name"] not in REMOVED]
    coordinated = candidate.is_coordinated_manifest(manifest)
    if coordinated:
        versions = {entry.name: entry.version for entry in runtime}
        for row in inventory["runtime_components"]:
            if row["name"] in {"pyqt6", "pyqt6-sip"}:
                row["version"] = versions[row["name"]]
                row["homepage"] = f"https://pypi.org/project/{row['name']}/{row['version']}/"
    if {row["name"]: row["version"] for row in inventory["runtime_components"]} != {entry.name: entry.version for entry in runtime}:
        raise ValueError("Engineering runtime inventory differs from effective lock")
    if python_target == python_targets.CP314_TARGET:
        cpython = [row for row in inventory["additional_components"] if row.get("id") == "cpython-runtime"]
        if len(cpython) != 1 or cpython[0].get("version") != "3.13.17":
            raise ValueError("Canonical CPython inventory differs from the reviewed transition")
        cpython[0].update(version="3.14.10", homepage="https://www.python.org/downloads/release/python-31410/")
    pins = {item["id"]: item for item in manifest["inputs"]}
    source_ids = (*SOURCE_IDS, "binding-source", "sip-source") if coordinated else SOURCE_IDS
    for source_id in source_ids:
        source = candidate.ordinary_path(candidate_root / "inputs" / pins[source_id]["filename"], file=True)
        candidate.verified(source, pins[source_id])
        input_pins[source] = pins[source_id]
    sip_input = candidate.coordinated_runtime(manifest) if coordinated else None
    if sip_input is not None:
        sip_wheel = candidate_root / "inputs" / sip_input["filename"]
        candidate.verified(sip_wheel, sip_input)
        input_pins[sip_wheel] = sip_input
    output.mkdir(parents=True)
    (output / "packaging").mkdir()
    (output / "wheelhouse").mkdir()
    runtime_stage = None
    if msvc_manifest is not None:
        runtime_stage = msvc_runtime_stage.prepare_stage(msvc_redist_root, output / "msvc-runtime", msvc_path)
    copy_inventory_documents(inventory, ROOT, output)
    write_lock(output / "requirements-locked.txt", runtime)
    (output / "packaging/requirements-build-locked.txt").write_bytes(build_path.read_bytes())
    shutil.copyfile(wheel, output / "wheelhouse" / wheel.name)
    if sha256(output / "wheelhouse" / wheel.name) != expected_wheel_hash:
        raise ValueError("Candidate wheel changed during staging")
    python_sources = {}
    if sip_input is not None:
        shutil.copyfile(sip_wheel, output / "wheelhouse" / sip_input["filename"])
        candidate.verified(output / "wheelhouse" / sip_input["filename"], sip_input)
        (output / "source-inputs").mkdir()
        for source_id in ("binding-source", "sip-source"):
            destination = output / "source-inputs" / pins[source_id]["filename"]
            shutil.copyfile(candidate_root / "inputs" / pins[source_id]["filename"], destination)
            candidate.verified(destination, pins[source_id])
            python_sources[source_id] = {**pins[source_id], "path": destination.relative_to(output).as_posix()}
    source_notices = {}
    for source_id in SOURCE_IDS:
        component_id = source_id.removesuffix("-source") + "-native"
        documents = collect_source_notices(candidate_root / "inputs" / pins[source_id]["filename"], output, component_id)
        source_notices[source_id] = {"input": pins[source_id], "documents": documents}
        inventory["additional_components"].append({
            "id": component_id, "name": source_id.removesuffix("-source"), "version": manifest["qt_version"],
            "declared_license": "LicenseRef-Qt-Source-Archive-Notices", "homepage": pins[source_id]["url"],
            "source": {"type": "repository-files", "paths": [row["path"] for row in documents]}, "supplemental_files": [],
        })
    write_json(output / "packaging/third-party-components.json", inventory)
    source_info = output / "docs/legal/SOURCE_AND_RELINK_V5.8.0.md"
    source_info.parent.mkdir(parents=True)
    limitations = profile_limitations(profile, manifest)
    source_info.write_text("# Engineering Qt source and notice review\n\n" + "\n".join(f"- {line}" for line in limitations)
                           + "\n\nExact input archives and copied notice digests are recorded in engineering-profile.json.\n",
                           encoding="utf-8")
    license_payload._load_inventory(output, output / "packaging/third-party-components.json")
    if python_target == python_targets.DEFAULT_TARGET:
        staged, missing = stage_wheels([*runtime, *build_entries], caches, output / "wheelhouse")
    else:
        staged, missing = stage_wheels([*runtime, *build_entries], caches, output / "wheelhouse", python_target)
    verify_unchanged_inputs(input_pins)
    if coordinated:
        verify_unchanged_inputs({output / row["path"]: row for row in python_sources.values()})
        candidate.verified(output / "wheelhouse" / sip_input["filename"], sip_input)
    if runtime_stage is not None and msvc_runtime_stage.validate_stage(output / "msvc-runtime", msvc_path) != runtime_stage:
        raise ValueError("Private Microsoft runtime stage changed during preparation")
    result = {"schema": "dupez.qt-engineering-profile.v1", "profile": profile,
              "production_locks_changed": False, "release_approved": False, "source_delivery_approved": False,
              "scope": "isolated engineering dependency/build/notices profile", "limitations": limitations,
              "base_inputs": {path.relative_to(ROOT).as_posix(): pin["sha256"] for path, pin in base_pins.items()},
              "candidate_manifest_sha256": manifest_hash, "preparation_receipt_sha256": receipt_hash,
              "candidate_wheel": {"path": "wheelhouse/" + wheel.name, "sha256": expected_wheel_hash},
              "removed_distributions": sorted(REMOVED), "runtime_distribution_count": len(runtime),
              "effective_runtime_lock_sha256": sha256(output / "requirements-locked.txt"),
              "effective_inventory_sha256": sha256(output / "packaging/third-party-components.json"),
              "source_notices": source_notices, "wheelhouse": staged, "missing_wheels": missing}
    if python_target == python_targets.CP314_TARGET:
        result["python_target"] = python_targets.metadata(python_target)
    if coordinated:
        result["python_source_inputs"] = python_sources
        result["binding_sip_requirement"] = manifest["binding_sip_requirement"]
        result["sip_runtime_input"] = sip_input
    if msvc_manifest is not None:
        result["msvc_runtime_mapping"] = {"manifest_sha256": input_pins[msvc_path]["sha256"],
                                          "package": msvc_manifest["package"],
                                          "binaries": msvc_manifest["binaries"], "distribution_approved": False}
        result["msvc_runtime_stage"] = {
            "path": "msvc-runtime",
            **{key: runtime_stage[key] for key in (
                "manifest_sha256", "package_sha256", "stage_receipt_sha256", "upstream_receipt_sha256")},
            "binaries": [{key: row[key] for key in ("name", "size", "sha256")}
                         for row in runtime_stage["binaries"]],
        }
    write_json(output / "engineering-profile.json", result)
    write_json(output / "engineering.sbom.json", profile_sbom(runtime, manifest, expected_wheel_hash, product_version,
                                                             msvc_manifest=msvc_manifest, python_target=python_target))
    if install:
        if missing:
            raise ValueError("Offline wheel cache is incomplete: " + ", ".join(missing))
        generated_pins = {path: input_pin(path) for path in (
            output / "requirements-locked.txt", output / "packaging/requirements-build-locked.txt",
            output / "packaging/third-party-components.json", output / "engineering-profile.json",
            output / "engineering.sbom.json", output / "wheelhouse" / wheel.name,
        )}
        if coordinated:
            generated_pins.update({output / row["path"]: input_pin(output / row["path"])
                                   for row in python_sources.values()})
            sip_output = output / "wheelhouse" / sip_input["filename"]
            generated_pins[sip_output] = input_pin(sip_output)
        if runtime_stage is not None:
            generated_pins.update({path: input_pin(path) for path in (output / "msvc-runtime").iterdir()})
        installed = (install_environment(output, product_version) if python_target == python_targets.DEFAULT_TARGET
                     else install_environment(output, product_version, python_target))
        verify_unchanged_inputs({**input_pins, **generated_pins})
        if runtime_stage is not None:
            msvc_runtime_stage.validate_stage(output / "msvc-runtime", msvc_path)
        write_json(output / "installation-receipt.json", installed)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-root", type=Path, required=True)
    parser.add_argument("--expected-wheel-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--wheel-cache", type=Path, action="append", default=[])
    parser.add_argument("--install-build-env", action="store_true")
    parser.add_argument("--product-version", default="5.8.0")
    parser.add_argument("--profile", choices=("frozen-raster", candidate.NO_NETWORK_PROFILE), default="frozen-raster")
    parser.add_argument("--python-target", choices=tuple(python_targets.TARGET_VERSIONS), default=python_targets.DEFAULT_TARGET)
    parser.add_argument("--msvc-redist-root", type=Path,
                        help="Verified Microsoft package output; required for the QtNetwork-free profile")
    args = parser.parse_args()
    result = prepare(args.candidate_root, args.expected_wheel_sha256, args.output, args.wheel_cache,
                     install=args.install_build_env, product_version=args.product_version, profile=args.profile,
                     msvc_redist_root=args.msvc_redist_root, python_target=args.python_target)
    print(json.dumps({"runtime_distributions": result["runtime_distribution_count"],
                      "missing_wheels": result["missing_wheels"], "release_approved": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
