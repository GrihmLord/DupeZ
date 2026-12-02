from __future__ import annotations

import copy
import hashlib
import io
from pathlib import Path
import tarfile
import zipfile

import pytest

from scripts import verify_cpython_native_sources as verifier


def project(body=""):
    return ('<Project xmlns="' + verifier.XML_NS["ms"] + '">' + body + "</Project>").encode()


@pytest.fixture
def members():
    result = {path: project() if path.endswith((".props", ".vcxproj")) else b"retained recipe\n"
              for path in verifier.REQUIRED}
    properties = "".join("<" + spec["property"] + ">$(ExternalsDir)" + spec["tag_prefix"] + "-" + spec["version"]
                         + "\\</" + spec["property"] + ">" for spec in verifier.SPECS.values())
    properties += "<opensslOutDir>$(ExternalsDir)openssl-bin-3.5.9\\$(ArchName)\\</opensslOutDir>"
    properties += "<libffiOutDir>$(libffiDir)$(ArchName)\\</libffiOutDir>"
    result["PCbuild/python.props"] = project("<PropertyGroup>" + properties + "</PropertyGroup>")
    result["PCbuild/get_externals.bat"] = ("\n".join(
        "set libraries=%libraries% " + row["tag_prefix"] + "-" + row["version"] for row in verifier.SPECS.values())
        + "\nset binaries=%binaries% openssl-bin-3.5.9\nset binaries=%binaries% libffi-3.4.4\n").encode()
    for name, spec in verifier.SPECS.items():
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
    return result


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


def tar_bytes(members, extra=None):
    stream = io.BytesIO()
    prefix = "Python-" + verifier.CPYTHON_VERSION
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
