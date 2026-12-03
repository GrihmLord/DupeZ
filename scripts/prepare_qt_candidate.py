#!/usr/bin/env python3
"""Prepare the reviewed, isolated Qt candidate; never update production locks.

Downloads are size/hash pinned. Qt archives are inspected before extraction;
their executables/scripts are never run. Only the pinned Riverbank Python
bundler is invoked in a new venv. Runtime installation is an explicit option.
"""
from __future__ import annotations

import argparse
import base64
import csv
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import engineering_python_target as python_targets

MANIFEST = ROOT / "packaging/qt-candidate-inputs.json"
RASTER_MANIFEST = ROOT / "packaging/qt-raster-inputs.json"
NO_NETWORK_MANIFEST = ROOT / "packaging/qt-raster-no-network-inputs.json"
CP314_MANIFEST = ROOT / "packaging/qt-raster-no-network-cp314-inputs.json"
CP314_SCHEMA = "dupez.qt-candidate-inputs.v6"
NO_NETWORK_PROFILE = "frozen-raster-no-qtnetwork"
PROFILE_SCHEMAS = {"review": "dupez.qt-candidate-inputs.v2",
                   "frozen-raster": "dupez.qt-candidate-inputs.v3",
                   NO_NETWORK_PROFILE: "dupez.qt-candidate-inputs.v5"}
LEGACY_NO_NETWORK_SCHEMA = "dupez.qt-candidate-inputs.v4"
COORDINATED_SCHEMA = PROFILE_SCHEMAS[NO_NETWORK_PROFILE]
COORDINATED_SIP_REQUIREMENT = "PyQt6-sip (>=13.13, <14)"
HOSTS = frozenset({"download.qt.io", "qt.mirror.constant.com", "files.pythonhosted.org"})
ROLES = frozenset({"source", "qt-prefix", "qt-helper", "builder-wheel", "binding-wheel", "runtime-wheel"})
MAX_FILE = 100 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024
VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
MODULES = frozenset({
    "QAxContainer", "QtBluetooth", "QtCore", "QtDBus", "QtDesigner", "QtGui", "QtHelp",
    "QtMultimedia", "QtMultimediaWidgets", "QtNetwork", "QtNfc", "QtOpenGL", "QtOpenGLWidgets",
    "QtPdf", "QtPdfWidgets", "QtPositioning", "QtPrintSupport", "QtQml", "QtQuick", "QtQuick3D",
    "QtQuickWidgets", "QtRemoteObjects", "QtSensors", "QtSerialPort", "QtSpatialAudio", "QtSql",
    "QtStateMachine", "QtSvg", "QtSvgWidgets", "QtTest", "QtTextToSpeech", "QtWebChannel",
    "QtWebSockets", "QtWidgets", "QtXml",
})
RETAINED_BINDINGS = frozenset({"QtCore", "QtGui", "QtNetwork", "QtWidgets", "QtOpenGL", "QtOpenGLWidgets",
                               "QtPrintSupport", "QtSvg", "QtSvgWidgets", "QtTest"})
RASTER_BINDINGS = RETAINED_BINDINGS - {"QtOpenGL", "QtOpenGLWidgets"}
NO_NETWORK_BINDINGS = RASTER_BINDINGS - {"QtNetwork"}
RASTER_EXCLUDED_NATIVE = frozenset({
    "PyQt6/QtOpenGL.pyd", "PyQt6/QtOpenGLWidgets.pyd",
    "PyQt6/Qt6/bin/Qt6OpenGL.dll", "PyQt6/Qt6/bin/Qt6OpenGLWidgets.dll",
    "PyQt6/Qt6/bin/opengl32sw.dll", "PyQt6/Qt6/bin/d3dcompiler_47.dll",
})
RASTER_EXCLUDED_UIC = "PyQt6/uic/widget-plugins/qtopenglwidgets.py"
MANIFEST_FIELDS = frozenset({"schema", "reviewed_on", "qt_version", "binding_version", "scope",
                             "retained_bindings", "excluded_bindings", "retained_plugins",
                             "translation_locales", "inputs"})
PLUGIN_PATHS = frozenset({
    "generic/qtuiotouchplugin.dll", "iconengines/qsvgicon.dll",
    "imageformats/qgif.dll", "imageformats/qicns.dll", "imageformats/qico.dll",
    "imageformats/qjpeg.dll", "imageformats/qsvg.dll", "imageformats/qtga.dll",
    "imageformats/qtiff.dll", "imageformats/qwbmp.dll", "imageformats/qwebp.dll",
    "networkinformation/qnetworklistmanager.dll", "platforms/qminimal.dll",
    "platforms/qoffscreen.dll", "platforms/qwindows.dll", "styles/qmodernwindowsstyle.dll",
    "tls/qschannelbackend.dll",
})
NETWORK_PLUGINS = frozenset({"generic/qtuiotouchplugin.dll",
                              "networkinformation/qnetworklistmanager.dll", "tls/qschannelbackend.dll"})
NO_NETWORK_PLUGINS = PLUGIN_PATHS - NETWORK_PLUGINS
NETWORK_NATIVE = frozenset({"PyQt6/QtNetwork.pyd", "PyQt6/Qt6/bin/Qt6Network.dll",
                           *("PyQt6/Qt6/plugins/" + name for name in NETWORK_PLUGINS)})
OMITTED_PLUGINS = frozenset({
    "sqldrivers/qsqlibase.dll", "sqldrivers/qsqlite.dll", "sqldrivers/qsqlmimer.dll",
    "sqldrivers/qsqloci.dll", "sqldrivers/qsqlodbc.dll", "sqldrivers/qsqlpsql.dll",
    "tls/qcertonlybackend.dll", "tls/qopensslbackend.dll",
})
OMITTED_UIC_PLUGINS = frozenset({
    "PyQt6/uic/widget-plugins/qtquickwidgets.py", "PyQt6/uic/widget-plugins/qtwebenginewidgets.py",
})


def check_url(url: str) -> None:
    if any(ord(char) < 33 for char in url) or "\\" in url or "%" in url:
        raise ValueError("Encoded/control download URL is not allowed")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname not in HOSTS
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.query or parsed.fragment):
        raise ValueError("Unreviewed download URL")


class ReviewedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def safe_member(name: str) -> None:
    path = PurePosixPath(name.rstrip("/"))
    if (not name or any(ord(char) < 32 for char in name) or path.is_absolute() or "\\" in name or ":" in name
            or any(part in {"", ".", ".."} for part in name.rstrip("/").split("/"))
            or any(part.endswith((".", " ")) for part in path.parts)
            or any(re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?", part, re.I)
                   for part in path.parts)):
        raise ValueError(f"Unsafe archive member: {name!r}")


def ordinary_path(path: Path, *, missing: bool = False, file: bool = False) -> Path:
    """Check unresolved ancestors so junctions cannot disappear in resolve()."""
    path = Path(os.path.abspath(path))
    for entry in [*reversed(path.parents), path]:
        try:
            info = entry.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise ValueError(f"Required path is absent: {entry}")
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Reparse path is not allowed: {entry}")
        predicate = stat.S_ISREG if entry == path and file else stat.S_ISDIR
        if not predicate(info.st_mode):
            raise ValueError(f"Unexpected path type: {entry}")
    return path


def system_directory(function_name: str = "GetSystemDirectoryW") -> Path:
    function = getattr(ctypes.WinDLL("kernel32", use_last_error=True), function_name)
    function.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    function.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    length = function(buffer, len(buffer))
    if not 0 < length < len(buffer) or buffer.value.startswith("\\\\"):
        raise ValueError("Trusted Windows directory is unavailable")
    return ordinary_path(Path(buffer.value))


def child_environment(private: Path) -> dict[str, str]:
    system = system_directory()
    windows = system_directory("GetWindowsDirectoryW")
    profile, temp = private / "profile", private / "temp"
    for path in (profile, temp):
        ordinary_path(path, missing=True)
        path.mkdir(parents=True, exist_ok=True)
    return {"SystemRoot": str(windows), "WINDIR": str(windows), "SystemDrive": windows.drive,
            "ComSpec": str(system / "cmd.exe"), "PATH": os.pathsep.join([str(system), str(windows)]),
            "PATHEXT": ".COM;.EXE;.BAT;.CMD", "OS": "Windows_NT",
            "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp),
            "USERPROFILE": str(profile), "HOME": str(profile), "LOCALAPPDATA": str(profile),
            "APPDATA": str(profile), "PYTHONNOUSERSITE": "1", "PIP_CONFIG_FILE": os.devnull}


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"Duplicate manifest field: {name}")
        result[name] = value
    return result


def load_manifest_snapshot(path: Path | None = None) -> tuple[dict, str]:
    path = MANIFEST if path is None else path
    ordinary_path(path, file=True)
    with path.open("rb") as source:
        raw = source.read(128 * 1024 + 1)
    if len(raw) > 128 * 1024:
        raise ValueError("Oversized candidate manifest")
    manifest = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(manifest, dict):
        raise ValueError("Unknown candidate manifest")
    profile = manifest_profile(manifest)
    raster = profile in {"frozen-raster", NO_NETWORK_PROFILE}
    coordinated = is_coordinated_manifest(manifest)
    if (set(manifest) != MANIFEST_FIELDS | ({"profile"} if raster else set())
            | ({"binding_sip_requirement"} if coordinated else set())
            | ({"python_target"} if manifest.get("schema") == CP314_SCHEMA else set())
            or profile is None or (raster and manifest.get("profile") != profile)):
        raise ValueError("Unknown candidate manifest")
    for field in ("qt_version", "binding_version"):
        if not isinstance(manifest[field], str) or not VERSION.fullmatch(manifest[field]):
            raise ValueError(f"Non-canonical candidate version: {field}")
    if (not isinstance(manifest["reviewed_on"], str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", manifest["reviewed_on"])
            or not isinstance(manifest["scope"], str) or not 1 <= len(manifest["scope"]) <= 1024
            or any(ord(char) < 32 for char in manifest["scope"])):
        raise ValueError("Invalid review metadata")
    for field in ("retained_bindings", "excluded_bindings"):
        names = manifest[field]
        modules = MODULES | {"QtQuickControls2"} if coordinated else MODULES
        if (not isinstance(names, list) or not names or any(not isinstance(name, str) or name not in modules for name in names)
                or len(set(names)) != len(names)):
            raise ValueError(f"Invalid candidate module names: {field}")
    retained, excluded = set(manifest["retained_bindings"]), set(manifest["excluded_bindings"])
    expected_bindings = NO_NETWORK_BINDINGS if profile == NO_NETWORK_PROFILE else RASTER_BINDINGS if raster else RETAINED_BINDINGS
    if retained != expected_bindings or retained & excluded or retained | excluded != modules:
        raise ValueError("Candidate module partition is incomplete or unsafe")
    plugins = manifest["retained_plugins"]
    if (not isinstance(plugins, list) or any(not isinstance(name, str) for name in plugins)
            or len(set(plugins)) != len(plugins)
            or set(plugins) != (NO_NETWORK_PLUGINS if profile == NO_NETWORK_PROFILE else PLUGIN_PATHS)):
        raise ValueError("Candidate plugin inventory differs from the reviewed profile")
    locales = manifest["translation_locales"]
    if (not isinstance(locales, list) or not 1 <= len(locales) <= 100
            or any(not isinstance(name, str) or not re.fullmatch(r"[a-z]{2}(?:_[A-Z]{2})?", name) for name in locales)
            or len(set(locales)) != len(locales)):
        raise ValueError("Invalid candidate translation locales")
    if not isinstance(manifest["inputs"], list) or not 1 <= len(manifest["inputs"]) <= 32:
        raise ValueError("Invalid candidate inputs")
    seen, ids = set(), set()
    for item in manifest["inputs"]:
        if not isinstance(item, dict) or item.get("role") not in ROLES:
            raise ValueError("Invalid candidate input role")
        fields = {"id", "role", "filename", "url", "size", "sha256"}
        if item["role"] in {"qt-prefix", "qt-helper"}:
            fields |= {"members", "member_listing_sha256"}
        if item["role"] in {"builder-wheel", "binding-wheel", "runtime-wheel"}:
            fields |= {"package", "version"}
        if set(item) != fields or any(not isinstance(item[name], str) for name in fields - {"size", "members"}):
            raise ValueError("Invalid candidate input schema")
        if not re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", item["id"]) or item["id"] in ids:
            raise ValueError("Invalid/duplicate candidate input identity")
        ids.add(item["id"])
        if "package" in item and (not re.fullmatch(r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*", item["package"])
                or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){1,3}", item["version"])):
            raise ValueError("Invalid candidate wheel requirement")
        if "members" in item and (type(item["members"]) is not int or not 1 <= item["members"] <= 20000
                or not re.fullmatch(r"[0-9a-f]{64}", item["member_listing_sha256"])):
            raise ValueError("Invalid candidate archive listing pin")
        safe_member(item["filename"])
        if "/" in item["filename"] or item["filename"].casefold() in seen:
            raise ValueError("Duplicate/non-flat input filename")
        seen.add(item["filename"].casefold())
        check_url(item["url"])
        if (type(item["size"]) is not int or not 0 < item["size"] <= MAX_FILE
                or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])):
            raise ValueError("Invalid candidate input pin")
    if sum(item["size"] for item in manifest["inputs"]) > 256 * 1024 * 1024:
        raise ValueError("Candidate exceeds total download budget")
    bindings = [item for item in manifest["inputs"] if item["role"] == "binding-wheel"]
    if len(bindings) != 1 or bindings[0]["package"] != "PyQt6" or bindings[0]["version"] != manifest["binding_version"]:
        raise ValueError("Binding wheel does not match candidate version")
    if coordinated:
        coordinated_runtime(manifest)
    return manifest, hashlib.sha256(raw).hexdigest()


def manifest_profile(manifest: dict) -> str | None:
    if manifest.get("schema") in {LEGACY_NO_NETWORK_SCHEMA, CP314_SCHEMA}:
        return NO_NETWORK_PROFILE
    return next((name for name, schema in PROFILE_SCHEMAS.items() if schema == manifest.get("schema")), None)


def is_coordinated_manifest(manifest: dict) -> bool:
    return manifest.get("schema") in {COORDINATED_SCHEMA, CP314_SCHEMA}


def manifest_python_target(manifest: dict) -> str:
    if manifest.get("schema") == CP314_SCHEMA:
        if manifest.get("python_target") != python_targets.CP314_TARGET:
            raise ValueError("Unreviewed coordinated engineering Python target")
        return python_targets.CP314_TARGET
    if "python_target" in manifest:
        raise ValueError("Historical manifest cannot declare another Python target")
    return python_targets.DEFAULT_TARGET


def coordinated_runtime(manifest: dict) -> dict:
    """Admit only the reviewed binding/SIP transition, never arbitrary overrides."""
    if (not is_coordinated_manifest(manifest) or manifest.get("profile") != NO_NETWORK_PROFILE
            or manifest.get("qt_version") != "6.12.1" or manifest.get("binding_version") != "6.12.1"
            or manifest.get("binding_sip_requirement") != COORDINATED_SIP_REQUIREMENT):
        raise ValueError("Unreviewed coordinated Qt/SIP contract")
    runtimes = [row for row in manifest["inputs"] if row.get("role") == "runtime-wheel"]
    target = manifest_python_target(manifest)
    abi = "cp314" if target == python_targets.CP314_TARGET else "cp313"
    if (len(runtimes) != 1 or runtimes[0].get("package") != "PyQt6-sip"
            or runtimes[0].get("version") != "13.13.1"
            or runtimes[0].get("filename", "").lower() != f"pyqt6_sip-13.13.1-{abi}-{abi}-win_amd64.whl"
            or not re.fullmatch(r"[0-9a-f]{64}", runtimes[0].get("sha256", ""))):
        raise ValueError("Coordinated candidate requires one pinned SIP wheel matching its Python target")
    if target == python_targets.CP314_TARGET and any(
            runtimes[0].get(key) != value for key, value in python_targets.CP314_SIP_PIN.items()):
        raise ValueError("Coordinated CPython 3.14 SIP artifact differs from the reviewed pin")
    for source_id, filename in (("binding-source", "pyqt6-6.12.1.tar.gz"), ("sip-source", "pyqt6_sip-13.13.1.tar.gz")):
        sources = [row for row in manifest["inputs"] if row.get("id") == source_id]
        if len(sources) != 1 or sources[0].get("role") != "source" or sources[0].get("filename") != filename:
            raise ValueError("Coordinated candidate lacks exact binding/SIP source inputs")
    return runtimes[0]


def load_manifest(path: Path | None = None) -> dict:
    return load_manifest_snapshot(path)[0]


def verified(path: Path, item: dict) -> None:
    ordinary_path(path, file=True)
    if path.stat().st_size != item["size"]:
        raise ValueError(f"Missing/incorrect input size: {path.name}")
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != item["sha256"]:
        raise ValueError(f"Input SHA256 mismatch: {path.name}")


def fetch(item: dict, destination: Path, cache: Path | None) -> None:
    cached = cache / item["filename"] if cache else None
    if cached and cached.exists():
        verified(cached, item)
        shutil.copyfile(cached, destination)
    else:
        check_url(item["url"])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), ReviewedRedirects())
        with opener.open(item["url"], timeout=60) as response, destination.open("xb") as output:
            total = 0
            while block := response.read(1024 * 1024):
                total += len(block)
                if total > item["size"]:
                    raise ValueError("Download exceeds pinned size")
                output.write(block)
    verified(destination, item)


def inspect_7z(path: Path, item: dict, tar: Path, env: dict | None = None) -> dict[str, str]:
    listing = subprocess.run([str(tar), "-tf", str(path)], capture_output=True,
                             check=True, timeout=120, env=env).stdout.decode("utf-8").splitlines()
    digest = hashlib.sha256(("\n".join(listing) + "\n").encode()).hexdigest()
    if len(listing) != item["members"] or digest != item["member_listing_sha256"]:
        raise ValueError("Archive listing differs from reviewed input")
    seen = set()
    for name in listing:
        safe_member(name)
        key = name.rstrip("/").casefold()
        if key in seen:
            raise ValueError("Case-colliding archive member")
        seen.add(key)
    verbose = subprocess.run([str(tar), "-tvf", str(path)], capture_output=True,
                             check=True, timeout=120, env=env).stdout.decode("utf-8").splitlines()
    expanded = 0
    entries = {}
    if len(verbose) != len(listing):
        raise ValueError("Archive listing count mismatch")
    for name, line in zip(listing, verbose):
        fields = line.split(maxsplit=8)
        if len(fields) != 9 or fields[0][0] not in {"-", "d"} or not fields[4].isdigit():
            raise ValueError("Archive link, special entry or unknown listing format")
        expanded += int(fields[4])
        entries[name.rstrip("/").casefold()] = fields[0][0]
    if expanded > MAX_EXPANDED:
        raise ValueError("Archive expansion exceeds candidate bound")
    return entries


def merge_namespace(namespace: dict[str, str], entries: dict[str, str]) -> None:
    staged = dict(namespace)
    for name, kind in sorted(entries.items(), key=lambda pair: (pair[0].count("/"), pair[0])):
        if name in staged and (kind != "d" or staged[name] != "d"):
            raise ValueError(f"Qt archives overlap a non-directory member: {name}")
        parts = PurePosixPath(name).parts
        if any(staged.get("/".join(parts[:n])) == "-" for n in range(1, len(parts))):
            raise ValueError("Archive member descends through an existing file")
        if kind == "-" and any(old.startswith(name + "/") for old in staged):
            raise ValueError("Archive file replaces an existing directory namespace")
        staged[name] = kind
    namespace.update(staged)


def inspect_wheel(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        if sum(member.file_size for member in archive.infolist()) > MAX_EXPANDED:
            raise ValueError("Wheel expansion exceeds candidate bound")
        seen = set()
        for member in archive.infolist():
            safe_member(member.filename)
            name = member.filename.rstrip("/").casefold()
            if name in seen:
                raise ValueError("Duplicate/case-colliding wheel member")
            seen.add(name)
            kind = (member.external_attr >> 16) & 0o170000
            if kind not in {0, stat.S_IFREG, stat.S_IFDIR}:
                raise ValueError("Wheel symlinks and special entries are unsupported")


def _record_digest(data: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")


def _wheel_record(archive: zipfile.ZipFile) -> str:
    records = [name for name in archive.namelist() if name.endswith(".dist-info/RECORD")]
    if len(records) != 1:
        raise ValueError("Candidate must have exactly one wheel RECORD")
    record = records[0]
    rows = list(csv.reader(io.StringIO(archive.read(record).decode("utf-8"))))
    expected = {name for name in archive.namelist() if not name.endswith("/")}
    seen = set()
    for row in rows:
        # PyQt-builder 1.20.1 writes its own unhashed RECORD row with the
        # Windows separator. No payload path or hash receives this exception.
        if row == [record.replace("/", "\\"), "", ""]:
            row = [record, "", ""]
        if len(row) != 3 or row[0] in seen or row[0] not in expected:
            raise ValueError("Invalid/duplicate wheel RECORD entry")
        name, digest, size = row
        seen.add(name)
        if name == record:
            if digest or size:
                raise ValueError("Wheel RECORD must not hash itself")
        else:
            payload = archive.read(name)
            if digest != _record_digest(payload) or size != str(len(payload)):
                raise ValueError(f"Wheel RECORD mismatch: {name}")
    if seen != expected:
        raise ValueError("Wheel RECORD does not cover every member")
    return record


def validate_candidate_wheel(path: Path, manifest: dict) -> dict:
    """Inspect bytes without importing Qt; reject undeclared native/browser payload."""
    if is_coordinated_manifest(manifest):
        coordinated_runtime(manifest)
    inspect_wheel(path)
    expected_bindings = {f"PyQt6/{name}.pyd" for name in manifest["retained_bindings"]}
    expected_libraries = {f"PyQt6/Qt6/bin/Qt6{name[2:]}.dll" for name in manifest["retained_bindings"]}
    if manifest.get("profile") not in {"frozen-raster", NO_NETWORK_PROFILE}:
        expected_libraries |= {"PyQt6/Qt6/bin/d3dcompiler_47.dll", "PyQt6/Qt6/bin/opengl32sw.dll"}
    expected_plugins = {"PyQt6/Qt6/plugins/" + name for name in manifest["retained_plugins"]}
    expected_translations = {f"PyQt6/Qt6/translations/qtbase_{name}.qm" for name in manifest["translation_locales"]}
    with zipfile.ZipFile(path) as archive:
        record = _wheel_record(archive)
        names = set(archive.namelist())
        metadata_root = record.removesuffix("RECORD")
        if any(not name.startswith(("PyQt6/", metadata_root)) for name in names):
            raise ValueError("Candidate contains an unexpected distribution root")
        natives = {name for name in names if PurePosixPath(name).suffix.lower() in {".dll", ".pyd", ".exe", ".sys"}}
        if natives != expected_bindings | expected_libraries | expected_plugins:
            raise ValueError("Candidate native inventory differs from reviewed profile")
        translations = {name for name in names if name.endswith(".qm")}
        if translations != expected_translations:
            raise ValueError("Candidate translation inventory differs from reviewed profile")
        for name in names:
            if (name in OMITTED_UIC_PLUGINS or name.endswith(".qml")
                    or (manifest.get("profile") in {"frozen-raster", NO_NETWORK_PROFILE} and name == RASTER_EXCLUDED_UIC)
                    or name.startswith(("PyQt6/Qt6/qml/", "PyQt6/Qt6/resources/", "PyQt6/Qt6/libexec/"))
                    or any(name == f"PyQt6/{module}.pyi" or name.startswith(f"PyQt6/bindings/{module}/")
                           for module in manifest["excluded_bindings"])):
                raise ValueError("Excluded module/browser data remains in candidate")
        metadata_name = record.removesuffix("RECORD") + "METADATA"
        metadata = archive.read(metadata_name).decode("utf-8")
        # The pinned Windows bundler can emit CRCRLF while rewriting METADATA.
        # Normalize solely for parsing; preserve the original bytes in the wheel.
        fields = Parser().parsestr(metadata.replace("\r\r\n", "\n"))
        if (fields.get_all("Name") != ["PyQt6"]
                or fields.get_all("Version") != [manifest["binding_version"]]
                or fields.get_all("Requires-Dist") != [manifest.get("binding_sip_requirement", "PyQt6-sip (>=13.8, <14)")]):
            raise ValueError("Candidate distribution metadata is inconsistent")
        return {"bindings": sorted(expected_bindings), "libraries": sorted(expected_libraries),
                "plugins": sorted(expected_plugins), "translations": sorted(translations),
                "native_members": [{"path": name, "sha256": hashlib.sha256(archive.read(name)).hexdigest()}
                                   for name in sorted(natives)],
                "metadata_sha256": hashlib.sha256(archive.read(metadata_name)).hexdigest(),
                "wheel_record_verified": True, "member_count": len(names)}


def restrict_candidate_wheel(source: Path, destination: Path, manifest: dict) -> dict:
    """Remove declared unsupported payload, preserve metadata, regenerate RECORD."""
    inspect_wheel(source)
    removed = []
    with zipfile.ZipFile(source) as original:
        record = _wheel_record(original)
        with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as output:
            rows = []
            for name in sorted(original.namelist()):
                if name.endswith("/") or name == record:
                    continue
                omit = (name in OMITTED_UIC_PLUGINS
                        or (manifest.get("profile") in {"frozen-raster", NO_NETWORK_PROFILE} and name in RASTER_EXCLUDED_NATIVE)
                        or (manifest.get("profile") in {"frozen-raster", NO_NETWORK_PROFILE} and name == RASTER_EXCLUDED_UIC)
                        or (manifest.get("profile") == NO_NETWORK_PROFILE and name in NETWORK_NATIVE)
                        or (name.startswith("PyQt6/Qt6/plugins/")
                            and name.removeprefix("PyQt6/Qt6/plugins/") in OMITTED_PLUGINS)
                        or (name.startswith("PyQt6/Qt6/translations/") and not name.startswith("PyQt6/Qt6/translations/qtbase_"))
                        or any(name in {f"PyQt6/{module}.pyd", f"PyQt6/{module}.pyi"}
                               or name.startswith(f"PyQt6/bindings/{module}/") for module in manifest["excluded_bindings"]))
                if omit:
                    removed.append(name)
                    continue
                payload = original.read(name)
                info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                output.writestr(info, payload)
                rows.append((name, _record_digest(payload), str(len(payload))))
            content = io.StringIO(newline="")
            writer = csv.writer(content, lineterminator="\n")
            writer.writerows([*rows, (record, "", "")])
            info = zipfile.ZipInfo(record, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            output.writestr(info, content.getvalue().encode("utf-8"))
    inventory = validate_candidate_wheel(destination, manifest)
    return {"removed_members": removed, "inventory": inventory}


def verify_candidate_origins(wheel: Path, manifest: dict, inputs: Path, tar: Path,
                             env: dict | None = None) -> dict:
    """Compare final native/catalog bytes to pinned archives, never a mutable prefix.

    RECORD establishes internal consistency only. The bundler or prefix could
    substitute bytes and regenerate RECORD, so this is a separate origin check.
    Binary origin is not a claim of a corresponding-source/compiler rebuild.
    """
    ordinary_path(wheel, file=True)
    with wheel.open("rb") as source:
        wheel_pin = {"size": os.fstat(source.fileno()).st_size,
                     "sha256": hashlib.file_digest(source, "sha256").hexdigest()}
    inventory = validate_candidate_wheel(wheel, manifest)
    items = [item for item in manifest["inputs"]
             if item["role"] in {"binding-wheel", "qt-prefix", "qt-helper"}]
    archives = {}
    for item in items:
        path = inputs / item["filename"]
        verified(path, item)
        if item["role"] == "binding-wheel":
            inspect_wheel(path)
            with zipfile.ZipFile(path) as source:
                archives[item["id"]] = {name.casefold(): "-" for name in source.namelist()
                                         if not name.endswith("/")}
        else:
            archives[item["id"]] = inspect_7z(path, item, tar, env)
    entries = []
    with zipfile.ZipFile(wheel) as final:
        names = sorted([entry["path"] for entry in inventory["native_members"]]
                       + inventory["translations"])
        for name in names:
            if name.startswith("PyQt6/Qt6/"):
                member = name.removeprefix("PyQt6/Qt6/")
                role = "qt-prefix"
                if member in {"bin/d3dcompiler_47.dll", "bin/opengl32sw.dll"}:
                    member, role = PurePosixPath(member).name, "qt-helper"
            else:
                member, role = name, "binding-wheel"
            origins = [item for item in items if item["role"] == role
                       and archives[item["id"]].get(member.casefold()) == "-"]
            if len(origins) != 1:
                raise ValueError(f"Candidate member needs exactly one pinned origin: {name}")
            item = origins[0]
            path = inputs / item["filename"]
            if role == "binding-wheel":
                with zipfile.ZipFile(path) as source:
                    upstream = source.read(member)
            else:
                upstream = subprocess.run([str(tar), "-xOf", str(path), member],
                                          capture_output=True, check=True, timeout=120, env=env).stdout
            payload = final.read(name)
            if payload != upstream:
                raise ValueError(f"Candidate bytes differ from pinned origin: {name}")
            entries.append({"path": name, "size": len(payload),
                            "sha256": hashlib.sha256(payload).hexdigest(),
                            "input_id": item["id"], "input_sha256": item["sha256"],
                            "archive_member": member})
    # Detect changed inputs during the comparison instead of signing off on a
    # receipt that only validated an earlier file state.
    for item in items:
        verified(inputs / item["filename"], item)
    try:
        verified(wheel, wheel_pin)
    except ValueError as error:
        raise ValueError("Candidate wheel changed during origin verification") from error
    return {"status": "exact-pinned-input-bytes", "native_count": len(inventory["native_members"]),
            "translation_count": len(inventory["translations"]), "members": entries,
            "wheel": wheel_pin,
            "corresponding_source_rebuild_proven": False}


def run(argv: list[str], cwd: Path, log: Path) -> None:
    env = child_environment(log.parent / "private")
    with log.open("ab") as output:
        subprocess.run(argv, cwd=cwd, env=env, stdout=output,
                       stderr=subprocess.STDOUT, check=True, timeout=300)


def prepare(output: Path, cache: Path | None, download_only: bool, install_runtime: bool,
            *, profile: str = "review", python_target: str = python_targets.DEFAULT_TARGET) -> dict:
    if profile not in PROFILE_SCHEMAS:
        raise ValueError("Unknown reviewed Qt profile")
    python_targets.version(python_target)
    if python_target == python_targets.CP314_TARGET:
        if profile != NO_NETWORK_PROFILE:
            raise ValueError("The CPython 3.14 engineering target requires the QtNetwork-free profile")
        python_targets.require_runtime(python_target)
    elif sys.platform != "win32" or sys.version_info[:2] != (3, 13) or struct.calcsize("P") != 8:
        raise ValueError("Use the reviewed Windows x64 CPython 3.13 interpreter")
    output = ordinary_path(output, missing=True)
    cache = ordinary_path(cache) if cache else None
    build_root = ordinary_path(ROOT / "build", missing=True)
    if (not build_root.is_relative_to(ROOT.resolve())
            or not output.is_relative_to(build_root) or output.exists()):
        raise ValueError("Output must be a fresh directory below this checkout's build/")
    manifest_path = NO_NETWORK_MANIFEST if profile == NO_NETWORK_PROFILE else RASTER_MANIFEST if profile == "frozen-raster" else None
    if python_target == python_targets.CP314_TARGET:
        manifest_path = CP314_MANIFEST
    manifest, manifest_sha256 = load_manifest_snapshot(manifest_path)
    expected_schema = manifest["schema"]
    if (manifest_profile(manifest) != profile
            or manifest.get("profile", "review") != profile
            or manifest_python_target(manifest) != python_target):
        raise ValueError("Requested Qt profile does not match manifest")
    output.mkdir(parents=True)
    inputs = output / "inputs"
    inputs.mkdir()
    for item in manifest["inputs"]:
        fetch(item, inputs / item["filename"], cache)
    receipt = {"schema": "dupez.qt-candidate-preparation.v2", "status": "inputs-verified",
               "production_locks_changed": False, "native_payload_executed": False,
               "manifest_sha256": manifest_sha256,
               "inputs": manifest["inputs"], "scope": manifest["scope"]}
    if profile != "review":
        receipt.update(schema=expected_schema.replace("inputs", "preparation"), profile=profile)
    if python_target == python_targets.CP314_TARGET:
        receipt["python_target"] = python_targets.metadata(python_target)
    if not download_only:
        tar = ordinary_path(system_directory() / "tar.exe", file=True)
        env = child_environment(output / "private")
        prefix = output / manifest["qt_version"] / "msvc2022_64"
        prefix.mkdir(parents=True)
        namespace = {}
        for item in manifest["inputs"]:
            path = inputs / item["filename"]
            if item["role"] in {"qt-prefix", "qt-helper"}:
                merge_namespace(namespace, inspect_7z(path, item, tar, env))
                subprocess.run([str(tar), "-xf", str(path), "-C", str(prefix)], check=True, timeout=120, env=env)
            elif item["filename"].endswith(".whl"):
                inspect_wheel(path)
        for name in ("d3dcompiler_47.dll", "opengl32sw.dll"):
            shutil.copyfile(prefix / name, prefix / "bin" / name)
        qconfig = (prefix / "mkspecs/qconfig.pri").read_text(encoding="utf-8")
        qt_version = re.search(r"^QT_VERSION[ \t]*=[ \t]*([^\s]+)[ \t]*$", qconfig, re.M)
        if not qt_version or qt_version.group(1) != manifest["qt_version"]:
            raise ValueError("Installer metadata does not match declared Qt version")
        (prefix / "translations").mkdir(exist_ok=True)
        builder = output / "builder-venv"
        log = output / "prepare.log"
        run([sys.executable, "-I", "-m", "venv", str(builder)], output, log)
        python = builder / "Scripts/python.exe"
        requirements = output / "builder-requirements.txt"
        requirements.write_text("\n".join(f"{item['package']}=={item['version']} --hash=sha256:{item['sha256']}"
                               for item in manifest["inputs"] if item["role"] == "builder-wheel") + "\n")
        run([str(python), "-I", "-m", "pip", "install", "--no-index", "--no-cache-dir", "--no-deps", "--require-hashes",
             "--find-links", str(inputs), "-r", str(requirements)], output, log)
        binding = next(item for item in manifest["inputs"] if item["role"] == "binding-wheel")
        canonical = output / f"PyQt6-{manifest['binding_version']}-cp310-abi3-win_amd64.whl"
        shutil.copyfile(inputs / binding["filename"], canonical)
        bundled_dir = output / "bundled-wheel"
        bundled_dir.mkdir()
        args = [str(python), "-I", "-c", "from pyqtbuild.bundle.bundle_main import main; raise SystemExit(main())", "--qt-dir", str(prefix), "--no-msvc-runtime",
                "--no-openssl", "--build-tag-suffix", {"review": "dupezcandidate", "frozen-raster": "dupezraster",
                                                       NO_NETWORK_PROFILE: "dupezrasternonet"}[profile]]
        for name in manifest["excluded_bindings"]:
            args.extend(["--exclude", name])
        args.append(str(canonical))
        run(args, bundled_dir, log)
        bundled_wheels = list(bundled_dir.glob("*.whl"))
        if len(bundled_wheels) != 1:
            raise ValueError("Bundler must produce exactly one candidate wheel")
        bundled = bundled_wheels[0]
        wheel_dir = output / "wheel"
        wheel_dir.mkdir()
        wheel = wheel_dir / bundled.name
        receipt["profile_restriction"] = restrict_candidate_wheel(bundled, wheel, manifest)
        receipt["upstream_origins"] = verify_candidate_origins(wheel, manifest, inputs, tar, env)
        with bundled.open("rb") as source:
            receipt["unrestricted_bundler_wheel"] = {"path": bundled.relative_to(output).as_posix(),
                "sha256": hashlib.file_digest(source, "sha256").hexdigest(), "size": bundled.stat().st_size}
        wheel_pin = receipt["upstream_origins"]["wheel"]
        verified(wheel, wheel_pin)
        wheel_hash = wheel_pin["sha256"]
        receipt.update(status="candidate-wheel-prepared", wheel={"path": wheel.relative_to(output).as_posix(),
                       **wheel_pin}, retained_bindings=manifest["retained_bindings"])
        if install_runtime:
            runtime = output / "runtime-venv"
            run([sys.executable, "-I", "-m", "venv", str(runtime)], output, log)
            sip = next(item for item in manifest["inputs"] if item["role"] == "runtime-wheel")
            requirements = output / "runtime-requirements.txt"
            requirements.write_text(f"{wheel} --hash=sha256:{wheel_hash}\n{inputs / sip['filename']} --hash=sha256:{sip['sha256']}\n")
            python = runtime / "Scripts/python.exe"
            run([str(python), "-I", "-m", "pip", "install", "--no-index", "--no-cache-dir", "--no-deps", "--require-hashes",
                 "-r", str(requirements)], output, log)
            run([str(python), "-I", "-m", "pip", "check"], output, log)
            receipt["runtime_venv"] = str(runtime.relative_to(output))
            receipt["pip_check"] = "passed"
    (output / "preparation-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, help="Optional verified input cache; read only")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--install-runtime", action="store_true", help="Create a separate candidate venv; do not run Qt")
    parser.add_argument("--profile", choices=tuple(PROFILE_SCHEMAS), default="review")
    parser.add_argument("--python-target", choices=tuple(python_targets.TARGET_VERSIONS), default=python_targets.DEFAULT_TARGET)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, args.cache, args.download_only, args.install_runtime,
                             profile=args.profile, python_target=args.python_target), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
