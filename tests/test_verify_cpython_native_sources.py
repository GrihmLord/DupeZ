from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import zipfile

import pytest

from scripts import verify_cpython_native_sources as verifier


def project(body=""):
    return ('<Project xmlns="' + verifier.XML_NS["ms"] + '">' + body + "</Project>").encode()


def make_members(python_target=verifier.python_targets.DEFAULT_TARGET):
    _version, _pin, specs, required = verifier.target_configuration(python_target)
    result = {path: project() if path.endswith((".props", ".vcxproj")) else b"retained recipe\n"
              for path in required}
    properties = "".join("<" + spec["property"] + ">$(ExternalsDir)" + spec["tag_prefix"] + "-" + spec["version"]
                         + "\\</" + spec["property"] + ">" for spec in specs.values())
    properties += "<opensslOutDir>$(ExternalsDir)openssl-bin-3.5.9\\$(ArchName)\\</opensslOutDir>"
    properties += "<libffiOutDir>$(libffiDir)$(ArchName)\\</libffiOutDir>"
    result["PCbuild/python.props"] = project("<PropertyGroup>" + properties + "</PropertyGroup>")
    result["PCbuild/get_externals.bat"] = ("\n".join(
        "set libraries=%libraries% " + row["tag_prefix"] + "-" + row["version"] for row in specs.values())
        + "\nset binaries=%binaries% openssl-bin-3.5.9\nset binaries=%binaries% libffi-3.4.4\n").encode()
    for name, spec in specs.items():
        if name not in {"openssl", "libffi"}:
            result[spec["projects"][-1]] = project('<ClCompile Include="$(' + spec["property"] + ')\\sample.c"/>')
    for path in ("PCbuild/_ssl.vcxproj", "PCbuild/_hashlib.vcxproj"):
        result[path] = project('<Import Project="openssl.props"/>')
    result["PCbuild/_ctypes.vcxproj"] = project('<Import Project="libffi.props"/>')
    for path in ("PCbuild/pyexpat.vcxproj", "PCbuild/_elementtree.vcxproj"):
        result[path] = project("".join('<ClCompile Include="..\\Modules\\expat\\' + name + '"/>'
                                       for name in ("xmlparse.c", "xmlrole.c", "xmltok.c")))
    result["Modules/expat/expat.h"] = b"#define XML_MAJOR_VERSION 2\n#define XML_MINOR_VERSION 8\n#define XML_MICRO_VERSION 5\n"
    result["Modules/expat/COPYING"] = b"retained license\n"
    if python_target == verifier.python_targets.CP314_TARGET:
        result["Modules/expat/expat.h"] = b"#define XML_MAJOR_VERSION 2\n#define XML_MINOR_VERSION 9\n#define XML_MICRO_VERSION 0\n"
        result["PCbuild/pythoncore.vcxproj"] = project(
            '<ProjectReference Include="zlib-ng.vcxproj"/>'
            '<AdditionalDependencies>zlib-ng$(PyDebugExt).lib;%(AdditionalDependencies)</AdditionalDependencies>'
            '<PreprocessorDefinitions>ZLIB_COMPAT;Py_BUILD_CORE</PreprocessorDefinitions>')
        zlib = result["PCbuild/zlib-ng.vcxproj"].decode().replace("</Project>", "")
        for name, filename in (("_EnsureZlibH", "zlib.h"), ("_EnsureZlibNgH", "zlib-ng.h")):
            zlib += f'<Target Name="{name}" Inputs="$(zlibNgDir)\\{filename}.in" Outputs="$(IntDir){filename}"/>'
        result["PCbuild/zlib-ng.vcxproj"] = (zlib + "</Project>").encode()
    return result


@pytest.fixture
def members():
    return make_members()


def test_expected_inventory_is_derived_and_has_only_six_sources(monkeypatch, members):
    monkeypatch.setattr(verifier, "cpython_members", lambda _: members)
    inventory = verifier.expected_inventory(Path("unused"))
    assert inventory == {"runtime_components": [], "additional_components": [
        {"id": "cpython-" + name, "version": spec["version"]} for name, spec in sorted(verifier.SPECS.items())]}
    metadata = verifier.declared_metadata(members)
    assert metadata["expat"]["version"] == "2.8.5"
    assert metadata["default_metadata_only"] is True
    assert metadata["original_build_overrides_proven"] is False
    assert len(metadata["build_metadata"]) == len(verifier.REQUIRED)


def test_header_inventory_is_distinct_from_compilation_members(members):
    members["PCbuild/_bz2.vcxproj"] = project(
        '<ClCompile Include="$(bz2Dir)\\actual.c"/><ClInclude Include="$(bz2Dir)\\listed-only.h"/>')
    row = verifier.declared_metadata(members)["external_defaults"]["bzip2"]
    assert row["direct_external_members"] == ["actual.c", "listed-only.h"]
    assert row["required_compilation_members"] == ["actual.c"]
    assert [entry["item_type"] for entry in row["direct_external_entries"]] == ["ClCompile", "ClInclude"]


@pytest.mark.parametrize("mutation", ["property-version", "fetch-version", "duplicate-property", "missing-fetch",
                                     "binary-fetch", "binary-output", "missing-import", "static-source", "expat-macro", "expat-selection"])
def test_metadata_disagreement_rejected(members, mutation):
    if mutation == "property-version":
        members["PCbuild/python.props"] = members["PCbuild/python.props"].replace(b"bzip2-1.0.8", b"bzip2-1.0.9")
    elif mutation == "fetch-version":
        members["PCbuild/get_externals.bat"] = members["PCbuild/get_externals.bat"].replace(b"xz-5.2.5", b"xz-5.2.6")
    elif mutation == "duplicate-property":
        members["PCbuild/python.props"] = members["PCbuild/python.props"].replace(b"</Project>", b"<bz2Dir>other</bz2Dir></Project>")
    elif mutation == "missing-fetch":
        members["PCbuild/get_externals.bat"] = members["PCbuild/get_externals.bat"].replace(b"zlib-1.3.1", b"other-1.3.1")
    elif mutation == "binary-fetch":
        members["PCbuild/get_externals.bat"] = members["PCbuild/get_externals.bat"].replace(b"openssl-bin-3.5.9", b"openssl-bin-3.5.8")
    elif mutation == "binary-output":
        members["PCbuild/python.props"] = members["PCbuild/python.props"].replace(b"$(libffiDir)$(ArchName)", b"other")
    elif mutation == "missing-import":
        members["PCbuild/_ssl.vcxproj"] = project()
    elif mutation == "static-source":
        members["PCbuild/_bz2.vcxproj"] = project()
    elif mutation == "expat-macro":
        members["Modules/expat/expat.h"] += b"#define XML_MICRO_VERSION 4\n"
    else:
        members["PCbuild/pyexpat.vcxproj"] = project()
    with pytest.raises(verifier.source.SourceInputError):
        verifier.declared_metadata(members)


@pytest.mark.parametrize("raw", [b"<!DOCTYPE Project><Project/>", b"<!ENTITY e 'test'><Project/>", b"\0<Project/>", b"<Project>", b"<Other/>"])
def test_project_xml_boundary(raw):
    with pytest.raises(verifier.source.SourceInputError):
        verifier.xml(raw)


def tar_bytes(members, extra=None, *, python_target=verifier.python_targets.DEFAULT_TARGET):
    stream = io.BytesIO()
    prefix = "Python-" + verifier.target_configuration(python_target)[0]
    with tarfile.open(fileobj=stream, mode="w:xz") as archive:
        directory = tarfile.TarInfo(prefix)
        directory.type = tarfile.DIRTYPE
        archive.addfile(directory)
        for name, raw in members.items():
            info = tarfile.TarInfo(prefix + "/" + name)
            info.size = len(raw)
            archive.addfile(info, io.BytesIO(raw))
        if extra is not None:
            archive.addfile(extra)
    return stream.getvalue()


def test_release_reader_holds_exact_bytes_and_retains_members(tmp_path, monkeypatch, members):
    path = tmp_path / "source.tar.xz"
    raw = tar_bytes(members)
    path.write_bytes(raw)
    monkeypatch.setattr(verifier, "CPYTHON_PIN", verifier.pin_bytes(raw))
    assert verifier.cpython_members(path) == members
    path.write_bytes(raw + b"changed")
    with pytest.raises(RuntimeError):
        verifier.cpython_members(path)


@pytest.mark.parametrize("kind", ["duplicate", "symlink", "wrong-root"])
def test_release_reader_rejects_unsafe_members(tmp_path, monkeypatch, members, kind):
    name = "Python-" + verifier.CPYTHON_VERSION + "/PCbuild/python.props"
    extra = tarfile.TarInfo(name if kind != "wrong-root" else "foreign/file")
    if kind == "symlink":
        members.pop("PCbuild/python.props")
        extra.type = tarfile.SYMTYPE
        extra.linkname = "../elsewhere"
    raw = tar_bytes(members, extra)
    path = tmp_path / "source.tar.xz"
    path.write_bytes(raw)
    monkeypatch.setattr(verifier, "CPYTHON_PIN", verifier.pin_bytes(raw))
    with pytest.raises(verifier.source.SourceInputError):
        verifier.cpython_members(path)


@pytest.fixture
def git_fixture(monkeypatch):
    raw = b"exact external source\n"
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    tree_bytes = b"100644 source.c\0" + bytes.fromhex(blob)
    tree = hashlib.sha1(b"tree " + str(len(tree_bytes)).encode() + b"\0" + tree_bytes).hexdigest()
    spec = copy.deepcopy(verifier.SPECS["bzip2"])
    spec.update({"commit": "a" * 40, "tree": tree})
    monkeypatch.setitem(verifier.SPECS, "bzip2", spec)
    row = {"path": "source.c", "mode": "100644", "type": "blob", "sha": blob, "size": len(raw)}
    capture = {"repository": "python/cpython-source-deps", "tag": "bzip2-1.0.8", "annotated_tag": None,
               "reference": {"ref": "refs/tags/bzip2-1.0.8", "object": {"type": "commit", "sha": spec["commit"]}},
               "commit": {"sha": spec["commit"], "tree": {"sha": tree}},
               "tree": {"sha": tree, "truncated": False, "tree": [row]}}
    return raw, capture


@pytest.mark.parametrize("mutation", ["tag", "commit", "truncated", "blob-hash", "case-alias", "symlink", "path", "size"])
def test_git_capture_rejects_unbound_or_unsafe_tree(git_fixture, mutation):
    _, capture = git_fixture
    if mutation == "tag":
        capture["reference"]["ref"] = "refs/tags/other"
    elif mutation == "commit":
        capture["reference"]["object"]["sha"] = "f" * 40
    elif mutation == "truncated":
        capture["tree"]["truncated"] = True
    elif mutation == "case-alias":
        row = dict(capture["tree"]["tree"][0], path="SOURCE.c")
        capture["tree"]["tree"].append(row)
    else:
        row = capture["tree"]["tree"][0]
        row.update({"sha": "f" * 40} if mutation == "blob-hash" else {"mode": "120000"} if mutation == "symlink"
                   else {"path": "../source.c"} if mutation == "path" else {"size": 33 * 1024 * 1024})
    with pytest.raises(verifier.source.SourceInputError):
        verifier.git_capture(capture, "bzip2")


@pytest.mark.parametrize("mutation", [None, "content", "prefix", "extra"])
def test_git_archive_compares_every_file_byte(tmp_path, git_fixture, mutation):
    raw, capture = git_fixture
    prefix = "cpython-source-deps-" + verifier.SPECS["bzip2"]["commit"] + "/"
    path = tmp_path / "source.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(("wrong/" if mutation == "prefix" else prefix) + "source.c", raw.replace(b"exact", b"other") if mutation == "content" else raw)
        if mutation == "extra":
            archive.writestr(prefix + "extra.c", b"extra")
    artifact = {"filename": path.name, **verifier.pin_bytes(path.read_bytes())}
    if mutation:
        with pytest.raises(verifier.source.SourceInputError):
            verifier.verify_git_archive(path, artifact, "bzip2", capture)
    else:
        result = verifier.verify_git_archive(path, artifact, "bzip2", capture)
        assert result["source_files"] == 1 and result["all_git_blob_ids_matched"] is True
        assert result["native_rebuild_proven"] is False


def test_git_blob_data_comparison_never_accepts_changed_bytes(tmp_path, git_fixture):
    raw, capture = git_fixture
    row = capture["tree"]["tree"][0]
    path = tmp_path / "inert.bin"
    path.write_bytes(raw)
    assert verifier.verify_git_blob(path, row)["sha256"] == hashlib.sha256(raw).hexdigest()
    path.write_bytes(raw.replace(b"exact", b"other"))
    with pytest.raises(verifier.source.SourceInputError):
        verifier.verify_git_blob(path, row)


def test_cp314_metadata_uses_new_static_dependencies_without_relabeling_legacy():
    target = verifier.python_targets.CP314_TARGET
    result = verifier.declared_metadata(make_members(target), python_target=target)
    assert result["cpython_version"] == "3.14.10"
    assert result["python_target"]["id"] == target
    assert result["expat"]["version"] == "2.9.0"
    external = result["external_defaults"]
    assert len(external) == 7 and "zlib" not in external
    assert external["zlib-ng"]["version"] == "2.2.4"
    assert external["zlib-ng"]["native_files"] == ["python314.dll"]
    assert {row["source_member"] for row in external["zlib-ng"]["generated_headers"]} == {"zlib.h.in", "zlib-ng.h.in"}
    assert external["zlib-ng"]["generated_outputs_rebuilt"] is False
    assert external["zstd"]["native_files"] == ["_zstd.pyd"]
    assert result["original_build_overrides_proven"] is False
    legacy = verifier.declared_metadata(make_members())
    assert legacy["cpython_version"] == "3.13.17"
    assert legacy["external_defaults"]["zlib"]["native_files"] == ["python313.dll"]
    assert "zstd" not in legacy["external_defaults"]


@pytest.mark.parametrize("mutation", ["old-expat", "wrong-zlib", "missing-reference", "wrong-library", "missing-compat", "wrong-generator", "missing-zstd"])
def test_cp314_metadata_rejects_cross_target_and_incomplete_selection(mutation):
    target = verifier.python_targets.CP314_TARGET
    members = make_members(target)
    if mutation == "old-expat":
        members["Modules/expat/expat.h"] = make_members()["Modules/expat/expat.h"]
    elif mutation == "wrong-zlib":
        members["PCbuild/python.props"] = members["PCbuild/python.props"].replace(b"zlib-ng-2.2.4", b"zlib-1.3.1")
    elif mutation == "missing-reference":
        members["PCbuild/pythoncore.vcxproj"] = members["PCbuild/pythoncore.vcxproj"].replace(b"zlib-ng.vcxproj", b"zlib.vcxproj")
    elif mutation == "wrong-library":
        members["PCbuild/pythoncore.vcxproj"] = members["PCbuild/pythoncore.vcxproj"].replace(b"zlib-ng$(PyDebugExt).lib", b"unrelated.lib")
    elif mutation == "missing-compat":
        members["PCbuild/pythoncore.vcxproj"] = members["PCbuild/pythoncore.vcxproj"].replace(b"ZLIB_COMPAT", b"OTHER")
    elif mutation == "wrong-generator":
        members["PCbuild/zlib-ng.vcxproj"] = members["PCbuild/zlib-ng.vcxproj"].replace(b"zlib.h.in", b"foreign.h.in")
    else:
        members["PCbuild/_zstd.vcxproj"] = project()
    with pytest.raises(verifier.source.SourceInputError):
        verifier.declared_metadata(members, python_target=target)


@pytest.mark.parametrize("target", ["windows-cpython-3.14.11-x64", "windows-cpython-3.14.10t-x64", "unknown"])
def test_unreviewed_target_rejected_before_archive_access(target):
    with pytest.raises(verifier.source.SourceInputError, match="Unreviewed"):
        verifier.target_configuration(target)


def test_cp314_reader_uses_independent_pin_and_root(tmp_path, monkeypatch):
    target = verifier.python_targets.CP314_TARGET
    members = make_members(target)
    raw = tar_bytes(members, python_target=target)
    path = tmp_path / "source.tar.xz"
    path.write_bytes(raw)
    monkeypatch.setattr(verifier, "CP314_PIN", verifier.pin_bytes(raw))
    assert verifier.cpython_members(path, python_target=target) == members
    inventory = verifier.expected_inventory(path, python_target=target)
    assert {row["id"] for row in inventory["additional_components"]} == {"cpython-" + name for name in verifier.CP314_SPECS}
    raw_legacy = tar_bytes(make_members())
    path.write_bytes(raw_legacy)
    with pytest.raises(RuntimeError):
        verifier.cpython_members(path, python_target=target)
    monkeypatch.setattr(verifier, "CP314_PIN", verifier.pin_bytes(raw_legacy))
    with pytest.raises(verifier.source.SourceInputError, match="root"):
        verifier.cpython_members(path, python_target=target)


def test_cp314_manifest_has_exact_new_sources_and_keeps_delivery_gaps(tmp_path):
    root = Path(__file__).resolve().parents[1]
    expected = {"runtime_components": [], "additional_components": [
        {"id": "cpython-" + name, "version": spec["version"]} for name, spec in verifier.CP314_SPECS.items()]}
    inventory = tmp_path / "inventory.json"
    inventory.write_text(json.dumps(expected))
    manifest = verifier.source.load_manifest(root / "packaging/native-transitive-source-inputs-cp314.json", inventory)
    rows = {row["id"]: row for row in manifest["components"]}
    assert "cpython-zlib" not in rows
    assert len(rows) == 7
    for name in ("zlib-ng", "zstd"):
        row = rows["cpython-" + name]
        assert verifier.CP314_SPECS[name]["commit"] in row["artifacts"][0]["url"]
        assert row["source_status"] == "upstream-source-pinned"
        assert row["gaps"]
    assert manifest["delivery_gaps"]


def test_new_git_component_requires_explicit_target_and_exact_commit_tree():
    with pytest.raises(verifier.source.SourceInputError, match="Unreviewed"):
        verifier.git_capture({}, "zlib-ng")
    spec = verifier.CP314_SPECS["zlib-ng"]
    capture = {"repository": "python/cpython-source-deps", "tag": "zlib-ng-2.2.4",
               "commit": {"sha": "a" * 40, "tree": {"sha": spec["tree"]}},
               "tree": {"sha": spec["tree"], "truncated": False}}
    with pytest.raises(verifier.source.SourceInputError, match="capture"):
        verifier.git_capture(capture, "zlib-ng", python_target=verifier.python_targets.CP314_TARGET)


@pytest.mark.parametrize("mutation", ["path", "hash", "size"])
def test_cp314_zstd_link_exception_cannot_admit_other_link_blobs(mutation):
    spec = verifier.CP314_SPECS["zstd"]
    path, pin = next(iter(spec["symlink_blobs"].items()))
    row = {"path": path, "mode": "120000", "type": "blob", **pin}
    if mutation == "path":
        row["path"] = "tests/cli-tests/bin/unreviewed"
    elif mutation == "hash":
        row["sha"] = "f" * 40
    else:
        row["size"] = 5
    capture = {"repository": "python/cpython-source-deps", "tag": "zstd-1.5.7",
               "reference": {"ref": "refs/tags/zstd-1.5.7", "object": {"type": "commit", "sha": spec["commit"]}},
               "commit": {"sha": spec["commit"], "tree": {"sha": spec["tree"]}},
               "tree": {"sha": spec["tree"], "truncated": False, "tree": [row]}}
    with pytest.raises(verifier.source.SourceInputError, match="Unsupported Git entry"):
        verifier.git_capture(capture, "zstd", python_target=verifier.python_targets.CP314_TARGET)
