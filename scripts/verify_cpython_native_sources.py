#!/usr/bin/env python3
"""Verify declared CPython native inputs as data, without building or loading them.

The selected source versions come from the exact CPython release archive. Git
tree correspondence and original DLL byte equality are separate observations;
neither establishes a native rebuild or complete corresponding source.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import stat
import sys
import tarfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import corresponding_source as source
from scripts import validate_frozen_runtime as runtime

CPYTHON_VERSION = "3.13.17"
CPYTHON_PIN = {"size": 23233336, "sha256": "6020bd10aff3bf4821be16f088ebb1591beb7b811dcd8fab1da8f7c22a7b27e7"}
XML_NS = {"ms": "http://schemas.microsoft.com/developer/msbuild/2003"}
SHA1 = re.compile(r"[0-9a-f]{40}\Z")
SPECS = {
    "bzip2": {"property": "bz2Dir", "tag_prefix": "bzip2", "version": "1.0.8",
              "commit": "05301997b2f9590f49c672cf3dfd3d3dfa7ad521", "tree": "933e65e88f0a28f9bcbc8abe5a4c12e3f618c043",
              "projects": ["PCbuild/_bz2.vcxproj"], "native_files": ["_bz2.pyd"]},
    "libffi": {"property": "libffiDir", "tag_prefix": "libffi", "version": "3.4.4",
               "commit": "73b247f34ef3ae1859b8c2c34d321d34ebc5db15", "tree": "dba0e3bd6143ae50d7017850345f7053775c6677",
               "projects": ["PCbuild/_ctypes.vcxproj", "PCbuild/libffi.props"], "native_files": ["_ctypes.pyd", "libffi-8.dll"]},
    "mpdecimal": {"property": "mpdecimalDir", "tag_prefix": "mpdecimal", "version": "4.0.0",
                  "commit": "48316ec025c1ebe500854c332be0a12c640c7301", "tree": "1ecd3b3fb74d2b6c93f384b553a6023a88e0de34",
                  "projects": ["PCbuild/_decimal.vcxproj"], "native_files": ["_decimal.pyd"]},
    "openssl": {"property": "opensslDir", "tag_prefix": "openssl", "version": "3.5.9",
                "commit": "9781f5eb703412922b70d69b4f1e10e54e1bd303", "tree": "218cf1783eae052d06108c7ee27762346f2c6c73",
                "projects": ["PCbuild/_ssl.vcxproj", "PCbuild/_hashlib.vcxproj", "PCbuild/openssl.props"],
                "native_files": ["_ssl.pyd", "_hashlib.pyd", "libcrypto-3.dll", "libssl-3.dll"]},
    "xz": {"property": "lzmaDir", "tag_prefix": "xz", "version": "5.2.5",
           "commit": "c6bc0c612605622aaef101a33a751f9de2ecc193", "tree": "2b8fb6a3c0b111c2175bec896b2a22448fd0ac4b",
           "projects": ["PCbuild/_lzma.vcxproj", "PCbuild/liblzma.vcxproj"], "native_files": ["_lzma.pyd"]},
    "zlib": {"property": "zlibDir", "tag_prefix": "zlib", "version": "1.3.1",
             "commit": "4dc98e1909830e2bdc2a9cc2236e3c5d5037335b", "tree": "7a0132f74b8152a3c8cab5cdaaac42234181d5b5",
             "projects": ["PCbuild/pythoncore.vcxproj"], "native_files": ["python313.dll"]},
}
BINARY_SPECS = {
    "openssl": {"commit": "ddb46a415b4995440723183e644f8d2c346567a2", "tree": "edb0e9ca0159dccac995a8601c4b58a52c7e2c37",
                "tag": "openssl-bin-3.5.9", "dlls": ["amd64/libcrypto-3.dll", "amd64/libssl-3.dll"]},
    "libffi": {"commit": "94cb9a1c7feb608adf2b9f8fe2dbd6925ffbf90d", "tree": "bf8087b61bea675a2d4ab393e25e017a9eea9734",
               "tag": "libffi-3.4.4", "dlls": ["amd64/libffi-8.dll"]},
}
REQUIRED = frozenset({
    "PCbuild/python.props", "PCbuild/get_externals.bat", "PCbuild/get_external.py",
    "PCbuild/prepare_libffi.bat", "PCbuild/prepare_ssl.bat", "PCbuild/prepare_ssl.py", "PCbuild/openssl.vcxproj",
    "PCbuild/pyexpat.vcxproj", "PCbuild/_elementtree.vcxproj",
    *(path for row in SPECS.values() for path in row["projects"]),
})


def require(condition: bool, message: str) -> None:
    if not condition:
        raise source.SourceInputError(message)


def pin_bytes(raw: bytes) -> dict:
    return {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def cpython_members(path: Path) -> dict[str, bytes]:
    """Read only needed regular members while the exact release archive is locked."""
    path = source.checked_path(path)
    result = {}
    prefix = "Python-" + CPYTHON_VERSION + "/"
    with runtime._locked_release_executable(path, expected_hash=CPYTHON_PIN["sha256"], expected_size=CPYTHON_PIN["size"]):
        with tarfile.open(path, mode="r:xz", tarinfo=source._BoundedTarInfo) as archive:
            for member in archive:
                if member.name == prefix.rstrip("/") and member.isdir():
                    continue
                require(member.name.startswith(prefix), "Unexpected CPython source root")
                relative = member.name.removeprefix(prefix)
                if relative not in REQUIRED and not relative.startswith("Modules/expat/"):
                    continue
                source._member_path(relative)
                if member.isdir():
                    continue
                require(member.isfile() and not member.issparse() and 0 <= member.size <= 2 * 1024 * 1024
                        and relative not in result, "Unsafe or duplicate CPython metadata member")
                stream = archive.extractfile(member)
                require(stream is not None, "Missing CPython metadata bytes")
                with stream:
                    raw = stream.read(member.size + 1)
                require(len(raw) == member.size, "Truncated CPython metadata")
                result[relative] = raw
                require(sum(len(value) for value in result.values()) <= 8 * 1024 * 1024,
                        "CPython metadata exceeds bound")
    require(REQUIRED <= result.keys() and "Modules/expat/expat.h" in result, "Required CPython source metadata is missing")
    return result


def xml(raw: bytes) -> ET.Element:
    require(len(raw) <= 2 * 1024 * 1024 and b"\0" not in raw, "Invalid project metadata")
    text = raw.decode("utf-8-sig")
    require("<!DOCTYPE" not in text.upper() and "<!ENTITY" not in text.upper(), "XML declarations are prohibited")
    try:
        result = ET.fromstring(text)
    except ET.ParseError as exc:
        raise source.SourceInputError("Invalid project XML") from exc
    require(result.tag == "{" + XML_NS["ms"] + "}Project", "Unexpected project XML root")
    return result


def declared_metadata(members: dict[str, bytes]) -> dict:
    """Cross-check release defaults and selected source edges; never evaluate MSBuild."""
    require(REQUIRED <= members.keys(), "Required build metadata is missing")
    props = xml(members["PCbuild/python.props"])
    fetch_lines = members["PCbuild/get_externals.bat"].decode("utf-8-sig").splitlines()
    external_lines = [line for line in fetch_lines if "set libraries=" in line]
    binary_lines = [line for line in fetch_lines if "set binaries=" in line]
    declarations = {}
    for name, spec in SPECS.items():
        nodes = props.findall(".//ms:" + spec["property"], XML_NS)
        require(len(nodes) == 1, "Duplicate or missing external property")
        text = nodes[0].text or ""
        match = re.fullmatch(r"\$\(ExternalsDir\)[\\/]*" + re.escape(spec["tag_prefix"]) + r"-([0-9]+(?:\.[0-9]+){1,3})[\\/]", text)
        require(match is not None, "External directory has unexpected syntax")
        version = match.group(1)
        tags = [tag for line in external_lines for tag in re.findall(r"\b" + re.escape(spec["tag_prefix"]) + r"-([0-9]+(?:\.[0-9]+){1,3})\b", line)]
        require(tags == [version] and version == spec["version"], "Property and fetch source versions differ")
        source_files = []
        compilation_files = []
        source_entries = []
        for project in spec["projects"]:
            tree = xml(members[project])
            for element in tree.iter():
                value = element.attrib.get("Include", "")
                if element.tag.rsplit("}", 1)[-1] in {"ClCompile", "ClInclude", "CustomBuild"} and value.startswith("$(" + spec["property"] + ")"):
                    relative = value.split(")", 1)[1].lstrip("\\/").replace("\\", "/")
                    source._member_path(relative)
                    source_files.append(relative)
                    item_type = element.tag.rsplit("}", 1)[-1]
                    source_entries.append({"member": relative, "item_type": item_type, "project": project,
                                           "condition": element.attrib.get("Condition")})
                    if item_type in {"ClCompile", "CustomBuild"}:
                        compilation_files.append(relative)
        if name not in {"openssl", "libffi"}:
            require(bool(compilation_files), "Expected static external compilation source selection is missing")
        declarations[name] = {"version": version, "source_tag": spec["tag_prefix"] + "-" + version,
                              "property": spec["property"], "projects": spec["projects"],
                              "direct_external_members": sorted(set(source_files)),
                              "direct_external_entries": source_entries,
                              "required_compilation_members": sorted(set(compilation_files)),
                              "native_files": spec["native_files"]}
    for name, spec in BINARY_SPECS.items():
        tags = [tag for line in binary_lines for tag in re.findall(r"\b" + re.escape(spec["tag"].rsplit("-", 1)[0]) + r"-[0-9.]+\b", line)]
        require(tags == [spec["tag"]], "Binary fetch default differs from reviewed dependency")
        declarations[name]["binary_tag"] = spec["tag"]
    for key, expected in (("opensslOutDir", "$(ExternalsDir)openssl-bin-" + SPECS["openssl"]["version"] + "\\$(ArchName)\\"),
                          ("libffiOutDir", "$(libffiDir)$(ArchName)\\")):
        nodes = props.findall(".//ms:" + key, XML_NS)
        require(len(nodes) == 1 and nodes[0].text == expected, "Binary output directory default differs")
    for project in ("PCbuild/_ssl.vcxproj", "PCbuild/_hashlib.vcxproj"):
        require(any(node.attrib.get("Project") == "openssl.props" for node in xml(members[project]).findall(".//ms:Import", XML_NS)),
                "OpenSSL project import is missing")
    require(any(node.attrib.get("Project") == "libffi.props" for node in xml(members["PCbuild/_ctypes.vcxproj"]).findall(".//ms:Import", XML_NS)),
            "libffi project import is missing")
    expat = members.get("Modules/expat/expat.h", b"").decode("utf-8-sig")
    numbers = [re.findall(r"^\s*#\s*define\s+XML_" + part + r"_VERSION\s+(\d+)\s*$", expat, re.M)
               for part in ("MAJOR", "MINOR", "MICRO")]
    require(all(len(values) == 1 for values in numbers), "Vendored Expat version macros differ")
    for project in ("PCbuild/pyexpat.vcxproj", "PCbuild/_elementtree.vcxproj"):
        compiled = {node.attrib.get("Include") for node in xml(members[project]).findall(".//ms:ClCompile", XML_NS)}
        require({"..\\Modules\\expat\\" + name for name in ("xmlparse.c", "xmlrole.c", "xmltok.c")} <= compiled,
                "Vendored Expat source selection differs")
    return {"cpython_version": CPYTHON_VERSION, "external_defaults": declarations,
            "expat": {"version": ".".join(values[0] for values in numbers), "source_subtree": "Modules/expat/",
                      "native_files": ["pyexpat.pyd", "_elementtree.pyd"],
                      "files": [{"member": name, **pin_bytes(raw)} for name, raw in sorted(members.items()) if name.startswith("Modules/expat/")]},
            "build_metadata": [{"member": name, **pin_bytes(members[name])} for name in sorted(REQUIRED)],
            "default_metadata_only": True, "original_build_overrides_proven": False}


def expected_inventory(cpython_archive: Path) -> dict:
    """Semantic inventory API used by the engineering source bundle collector."""
    metadata = declared_metadata(cpython_members(cpython_archive))
    return {"runtime_components": [], "additional_components": [
        {"id": "cpython-" + name, "version": row["version"]}
        for name, row in sorted(metadata["external_defaults"].items())]}


def git_capture(data: dict, name: str, *, binary: bool = False) -> dict[str, dict]:
    """Bind complete Git tree metadata to the independently captured commit/tree."""
    spec = (BINARY_SPECS if binary else SPECS)[name]
    repository = "python/cpython-" + ("bin" if binary else "source") + "-deps"
    tag = spec["tag"] if binary else spec["tag_prefix"] + "-" + spec["version"]
    require(data["repository"] == repository and data["tag"] == tag and data["commit"]["sha"] == spec["commit"]
            and data["commit"]["tree"]["sha"] == data["tree"]["sha"] == spec["tree"]
            and data["tree"]["truncated"] is False, "Unexpected official Git capture")
    ref = data["reference"]
    require(ref["ref"] == "refs/tags/" + tag, "Unexpected Git tag reference")
    obj = ref["object"]
    if obj["type"] == "tag":
        annotated = data["annotated_tag"]
        require(annotated["sha"] == obj["sha"] and annotated["tag"] == tag, "Annotated Git tag differs")
        obj = annotated["object"]
    require(obj["type"] == "commit" and obj["sha"] == spec["commit"], "Git tag points to another commit")
    rows = data["tree"]["tree"]
    require(isinstance(rows, list) and 0 < len(rows) < 20000, "Git tree exceeds bounds")
    paths, folded = {}, set()
    for row in rows:
        path = source._member_path(row["path"])
        require(path.casefold() not in folded and SHA1.fullmatch(row["sha"]) is not None,
                "Duplicate or invalid Git tree entry")
        require((row["type"], row["mode"]) in {("tree", "040000"), ("blob", "100644"), ("blob", "100755")},
                "Unsupported Git entry kind")
        if row["type"] == "blob":
            require(type(row.get("size")) is int and 0 <= row["size"] <= 32 * 1024 * 1024, "Git blob exceeds bounds")
        folded.add(path.casefold())
        paths[path] = row
    dirs = {"", *(path for path, row in paths.items() if row["type"] == "tree")}
    children = {directory: [] for directory in dirs}
    for path, row in paths.items():
        parent, _, leaf = path.rpartition("/")
        require(parent in dirs, "Git tree parent is absent")
        children[parent].append((leaf, row))
    for directory, entries in children.items():
        payload = b"".join(row["mode"].lstrip("0").encode() + b" " + leaf.encode("utf-8") + b"\0" + bytes.fromhex(row["sha"])
                           for leaf, row in sorted(entries, key=lambda item: (item[0] + ("/" if item[1]["type"] == "tree" else "")).encode("utf-8")))
        digest = hashlib.sha1(b"tree " + str(len(payload)).encode() + b"\0" + payload).hexdigest()
        require(digest == (spec["tree"] if not directory else paths[directory]["sha"]), "Git tree object digest differs")
    return {path: row for path, row in paths.items() if row["type"] == "blob"}


def verify_git_archive(path: Path, artifact: dict, name: str, capture: dict) -> dict:
    """Verify every regular source file against its immutable Git blob identity."""
    expected = git_capture(capture, name)
    path = source.checked_path(path)
    with runtime._locked_release_executable(path, expected_hash=artifact["sha256"], expected_size=artifact["size"]):
        inspection = source.verify_artifact(path, artifact)
        prefix = "cpython-source-deps-" + SPECS[name]["commit"] + "/"
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            require(len({entry.filename.casefold() for entry in entries}) == len(entries), "Case-aliased source archive")
            files = {}
            for entry in entries:
                source._member_path(entry.filename)
                require(entry.filename.startswith(prefix), "Unexpected source archive prefix")
                if entry.is_dir():
                    continue
                relative = entry.filename.removeprefix(prefix)
                require(relative in expected and entry.file_size == expected[relative]["size"]
                        and stat.S_IFMT(entry.external_attr >> 16) in {0, stat.S_IFREG}, "Source archive differs from regular Git tree files")
                files[relative] = entry
            require(set(files) == set(expected), "Source archive and Git file inventories differ")
            for relative, entry in files.items():
                digest = hashlib.sha1(b"blob " + str(entry.file_size).encode() + b"\0")
                with archive.open(entry) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                require(digest.hexdigest() == expected[relative]["sha"], "Source bytes differ from immutable Git blob")
    return {**inspection, "source_files": len(expected), "all_git_blob_ids_matched": True,
            "git_commit": SPECS[name]["commit"], "git_tree": SPECS[name]["tree"], "native_rebuild_proven": False}


def verify_git_blob(path: Path, row: dict) -> dict:
    """Hash a bounded data input and check its Git blob identity without loading it."""
    path = source.checked_path(path)
    require(row.get("type") == "blob" and row.get("mode") in {"100644", "100755"}
            and type(row.get("size")) is int and 0 <= row["size"] <= 8 * 1024 * 1024
            and SHA1.fullmatch(row.get("sha", "")) is not None, "Unexpected comparison blob")
    with path.open("rb") as stream:
        raw = stream.read(row["size"] + 1)
    require(len(raw) == row["size"], "Comparison file size differs")
    digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    require(digest == row["sha"], "Comparison bytes differ from immutable Git blob")
    return {**pin_bytes(raw), "git_blob": row["sha"]}
