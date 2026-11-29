"""Reject unreviewed Qt native build inputs without starting compilers."""
import io
import os
import tarfile
from unittest.mock import Mock
import zipfile

import pytest

from scripts.native_rebuild import build_qt_tools as tools
from scripts.native_rebuild import build_qt_core as core


def zip_bytes(names, *, mode=0o100644):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name in names:
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = mode << 16
            archive.writestr(entry, b"fixed tool input")
    return stream.getvalue()


@pytest.mark.parametrize("name", ["../escape", "/root", "C:/root", "file:stream", "a/../b", "a//b", "a/trailing.",
                                  "a/trailing ", "NUL", "a/CON.txt", "a/\x01b", "a/%2e%2e/b", "a/<x>", "a/*x"])
def test_qt_tool_archive_rejects_windows_unsafe_paths(name):
    with pytest.raises(ValueError, match="Unsafe"):
        tools.archive_files(zip_bytes([name]), prefix="")


def test_qt_tool_archive_rejects_case_aliases():
    with pytest.raises(ValueError, match="Duplicate"):
        tools.archive_files(zip_bytes(["bin/tool.exe", "BIN/Tool.exe"]), prefix="")


@pytest.mark.parametrize("mode", [0o120777, 0o020600, 0o060600])
def test_qt_tool_archive_rejects_nonregular_types(mode):
    with pytest.raises(ValueError, match="type"):
        tools.archive_files(zip_bytes(["tool"], mode=mode), prefix="")


def test_qt_tool_archive_requires_reviewed_root():
    with pytest.raises(ValueError, match="Unsafe"):
        tools.archive_files(zip_bytes(["wrong/bin/tool.exe"]), prefix="expected/")


def test_qt_tool_archive_accepts_ordinary_members_without_extraction(tmp_path):
    assert tools.archive_files(zip_bytes(["expected/bin/tool.exe"]), prefix="expected/") == {
        "expected/bin/tool.exe": b"fixed tool input"}
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("url", ["http://github.com/x", "https://example.invalid/x", "https://github.com.evil.invalid/x",
                                 "https://user@github.com/x", "https://github.com:444/x", "https://github.com/x#fragment"])
def test_qt_tool_download_rejects_unapproved_url(url):
    with pytest.raises(ValueError, match="Unapproved"):
        tools.safe_url(url)


def test_qt_tool_pin_rejects_oversized_cached_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tools.common, "ROOT", tmp_path)
    path = tmp_path / "tool.zip"
    path.write_bytes(b"extra data")
    with pytest.raises(ValueError, match="Pinned"):
        tools.capture(path, 2, "0" * 64)


def tar_bytes(names, *, kind=tarfile.REGTYPE):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:xz") as archive:
        for name in names:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.linkname = "target" if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE) else ""
            member.size = 3 if kind == tarfile.REGTYPE else 0
            archive.addfile(member, io.BytesIO(b"abc") if member.size else None)
    return stream.getvalue()


@pytest.mark.parametrize("name", ["../escape", "/root", "C:/root", "file:stream", "a/../b", "a//b", "a/trailing.",
                                  "a/trailing ", "NUL", "a/CON.txt", "a/\x01b", "a/%2e%2e/b", "a/<x>", "a/*x"])
def test_qt_source_rejects_unsafe_paths(name):
    with pytest.raises(ValueError, match="Unsafe"):
        core.source_files(tar_bytes([name]))


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE])
def test_qt_source_rejects_nonregular_types(kind):
    with pytest.raises(ValueError, match="type"):
        core.source_files(tar_bytes(["member"], kind=kind))


def test_qt_source_rejects_case_aliases():
    with pytest.raises(ValueError, match="Duplicate"):
        core.source_files(tar_bytes(["a/file", "A/File"]))


def test_qt_source_rejects_file_parent_collision():
    with pytest.raises(ValueError, match="parent"):
        core.source_files(tar_bytes(["a", "A/file"]))


def test_qt_source_reader_does_not_extract(tmp_path):
    assert core.source_files(tar_bytes(["src/core.cpp"])) == {"src/core.cpp": b"abc"}
    assert list(tmp_path.iterdir()) == []


def test_qt_source_rejects_oversized_pax_before_parsing(monkeypatch):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:xz", format=tarfile.PAX_FORMAT) as archive:
        member = tarfile.TarInfo("source")
        member.pax_headers = {"comment": "x" * 4096}
        archive.addfile(member)
    monkeypatch.setattr(core.corresponding_source, "MAX_METADATA_HEADER_BYTES", 64)
    with pytest.raises(core.corresponding_source.SourceInputError, match="parser input"):
        core.source_files(stream.getvalue())


def test_qt_source_rejects_sparse_records_before_expansion():
    with pytest.raises(core.corresponding_source.SourceInputError, match="sparse"):
        core.source_files(tar_bytes(["sparse"], kind=tarfile.GNUTYPE_SPARSE))


def test_qt_public_source_removes_only_declared_root():
    root = "qtbase-everywhere-src-6.12.1/"
    assert core.source_files(tar_bytes([root + "src/core.cpp"]), prefix=root) == {"src/core.cpp": b"abc"}
    with pytest.raises(ValueError, match="prefix"):
        core.source_files(tar_bytes(["other/src/core.cpp"]), prefix=root)
    with pytest.raises(ValueError, match="Unreviewed"):
        core.source_files(tar_bytes(["other/src/core.cpp"]), prefix="other/")


@pytest.mark.parametrize("names,match", [(["qtbase-everywhere-src-6.12.1/", "qtbase-everywhere-src-6.12.1"], "Duplicate"),
                                       (["qtbase-everywhere-src-6.12.1////"], "Unsafe")])
def test_qt_public_source_rejects_duplicate_or_malformed_root_marker(names, match):
    with pytest.raises(ValueError, match=match):
        core.source_files(tar_bytes(names, kind=tarfile.DIRTYPE), prefix="qtbase-everywhere-src-6.12.1/")


def test_qt_public_source_rejects_file_root_marker():
    with pytest.raises(ValueError, match="not a directory"):
        core.source_files(tar_bytes(["qtbase-everywhere-src-6.12.1"]), prefix="qtbase-everywhere-src-6.12.1/")


def test_qt_core_plan_limits_features_and_explicit_tools(tmp_path):
    config = core.settings(tmp_path)
    assert config["CMAKE_MAKE_PROGRAM"] == core.NINJA.as_posix()
    assert config["CMAKE_CXX_COMPILER"].endswith("/x86_64-w64-mingw32-clang++.exe")
    assert all(config[key] == "OFF" for key in ("FEATURE_gui", "FEATURE_network", "FEATURE_windeployqt",
                                               "QT_BUILD_TESTS", "QT_BUILD_EXAMPLES"))
    assert config["BUILD_WITH_PCH"] == "ON"
    assert "FEATURE_precompile_header" not in config and "FEATURE_opengl" not in config
    assert all(config[key] == "OFF" for key in ("CMAKE_FIND_USE_PACKAGE_REGISTRY", "CMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY",
                                               "CMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH", "CMAKE_FIND_USE_CMAKE_ENVIRONMENT_PATH"))
    assert config["FETCHCONTENT_FULLY_DISCONNECTED"] == "ON"
    assert "--no-default-config" in config["CMAKE_C_FLAGS"]
    assert "--no-default-config" in config["CMAKE_CXX_FLAGS"]
    assert "-fuse-ld=lld" in config["CMAKE_SHARED_LINKER_FLAGS"]
    forwarded = config["CMAKE_TRY_COMPILE_PLATFORM_VARIABLES"].split(";")
    assert {"CMAKE_SHARED_LINKER_FLAGS", "CMAKE_MODULE_LINKER_FLAGS", "CMAKE_EXE_LINKER_FLAGS"} <= set(forwarded)
    assert all(name in config for name in forwarded)
    assert config["CMAKE_STRIP"] == (core.common.TOOLCHAIN / "bin/llvm-strip.exe").as_posix()
    assert core.commands(tmp_path)[1] == [str(core.CMAKE), "--build", str(tmp_path), "--target", "Core", "--parallel", "2", "--verbose"]
    assert core.commands(tmp_path, workers=1)[1] == [str(core.CMAKE), "--build", str(tmp_path), "--target", "Core", "--parallel", "1", "--verbose"]


@pytest.mark.parametrize("workers", [0, 3, True])
def test_qt_core_compiler_workers_are_bounded(tmp_path, workers):
    with pytest.raises(ValueError, match="Unreviewed Qt compiler worker count"):
        core.commands(tmp_path, workers=workers)


def test_qt_core_driver_rejects_unreviewed_executable(tmp_path):
    with pytest.raises(ValueError, match="Unreviewed"):
        core.run(["unreviewed.exe"], cwd=tmp_path, env={}, log=tmp_path / "log", timeout=1)


@pytest.mark.skipif(os.name != "nt", reason="Windows deny-write input handles")
def test_mutated_staged_source_stops_before_process_launch(tmp_path, monkeypatch):
    monkeypatch.setattr(core.common, "ROOT", tmp_path)
    source = tmp_path / "source.cpp"
    source.write_bytes(b"archive-derived expected source")
    expected = core.common.pin(source)
    source.write_bytes(b"modified staged source")
    launch = Mock(side_effect=AssertionError("compiler must not start"))
    monkeypatch.setattr(core.process, "run_owned", launch)
    with pytest.raises(ValueError, match="Locked input pin differs"):
        with core.common.held_file(expected):
            core.run([str(core.CMAKE), "--version"], cwd=tmp_path, env={}, log=tmp_path / "run.log", timeout=1)
    launch.assert_not_called()
    assert not (tmp_path / "run.log").exists()
