"""Build only QtCore from pinned Qt 6.12.1 source using private LLVM-MinGW tools.

The default prepares a reviewable plan without running CMake or a compiler.
This alternative C++ ABI is not a replacement for the retained MSVC/PyQt runtime.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.native_rebuild import build_qt_tools as qt_tools
from scripts.native_rebuild import common, process
from scripts import corresponding_source

ROOT, BASE = common.ROOT, qt_tools.BASE
SOURCE = BASE / "s"
SOURCE_INPUTS = {
    "public": {"path": ROOT / "build/qt6121-inputs-20261124/public-source/qtbase-everywhere-src-6.12.1.tar.xz",
               "pin": (51507200, "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53"),
               "prefix": "qtbase-everywhere-src-6.12.1/"},
    "installer": {"path": ROOT / "build/qt6121-inputs-20261124/cache/qtbase-everywhere-src-6.12.1.tar.xz",
                  "pin": (51329912, "0f7beb918a8a38e3c0abae625e4865156b778e001c4717ac43df25d0e3a99813"),
                  "prefix": ""},
}
CMAKE = BASE / "tools/cmake/cmake-4.3.2-windows-x86_64/bin/cmake.exe"
NINJA = BASE / "tools/ninja/ninja.exe"
OFF_FEATURES = ("gui", "network", "sql", "dbus", "xml", "concurrent", "testlib", "printsupport",
                "widgets", "icu", "system_zlib", "system_pcre2", "system_doubleconversion",
                "zstd", "system_libb2", "pkg_config", "windeployqt")
TRY_COMPILE_VARIABLES = ("CMAKE_EXE_LINKER_FLAGS", "CMAKE_SHARED_LINKER_FLAGS", "CMAKE_MODULE_LINKER_FLAGS",
                         "CMAKE_LINKER", "CMAKE_AR", "CMAKE_RANLIB", "CMAKE_RC_COMPILER", "CMAKE_STRIP",
                         "CMAKE_OBJCOPY", "CMAKE_NM", "CMAKE_MAKE_PROGRAM")
OWNERSHIP = {"launch_suspended": True, "job_assigned_before_resume": True,
             "inherited_handles": "log-only", "active_processes_after_cleanup": 0}


class QtTarInfo(corresponding_source._BoundedTarInfo):
    """Reject malformed directory headers before tarfile strips their slashes."""

    @classmethod
    def frombuf(cls, buf, encoding, errors):
        if len(buf) == tarfile.BLOCKSIZE and buf[156:157] == tarfile.DIRTYPE:
            common.require(not buf[:100].split(b"\0", 1)[0].endswith(b"//"), "Unsafe Qt source directory header")
        return super().frombuf(buf, encoding, errors)

    @classmethod
    def _frombuf(cls, buf, encoding, errors, *, dircheck=True):
        # Patched Python 3.13+ dispatches through this entry point instead.
        if len(buf) == tarfile.BLOCKSIZE and buf[156:157] == tarfile.DIRTYPE:
            common.require(not buf[:100].split(b"\0", 1)[0].endswith(b"//"), "Unsafe Qt source directory header")
        return super()._frombuf(buf, encoding, errors, dircheck=dircheck)


def source_files(raw: bytes, *, prefix: str = "") -> dict[str, bytes]:
    """Preflight a bounded tar snapshot; never let tarfile extract paths or links."""
    common.require(prefix in {"", "qtbase-everywhere-src-6.12.1/"}, "Unreviewed Qt source root prefix")
    result, seen, total = {}, set(), 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r|xz", tarinfo=QtTarInfo) as archive:
        for index, member in enumerate(archive):
            common.require(index < 30000, "Qt source member count exceeds bound")
            common.require(not member.pax_headers.get("path", "").endswith("//"), "Unsafe Qt source PAX path")
            if prefix and member.name in {prefix, prefix.rstrip("/")}:
                common.require(member.isdir() and member.size == 0, "Qt source root is not a directory")
                common.require("" not in seen, "Duplicate Qt source root")
                seen.add("")
                continue
            common.require(member.name.startswith(prefix), "Qt source root prefix differs")
            name = member.name[len(prefix):].rstrip("/")
            parts = name.split("/")
            common.require(0 < len(name) <= 512 and not any(char in name for char in '\\:<>"|?*%')
                           and all(part not in {"", ".", ".."} and not part.endswith((".", " "))
                                   and not any(ord(char) < 32 for char in part)
                                   and not re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?", part, re.I)
                                   for part in parts), "Unsafe Qt source path")
            common.require(name.casefold() not in seen, "Duplicate Qt source path")
            seen.add(name.casefold())
            common.require((member.isfile() or member.isdir()) and not member.issparse(), "Unsupported Qt source member type")
            total += member.size
            common.require(0 <= member.size <= 32 * 1024 * 1024 and total <= 320 * 1024 * 1024,
                           "Qt source expansion exceeds bound")
            if member.isfile():
                body = archive.extractfile(member).read(member.size + 1)
                common.require(len(body) == member.size, "Truncated Qt source member")
                result[name] = body
    common.require(result, "Empty Qt source archive")
    # A file must never also act as a parent directory, including case aliases.
    keys = {name.casefold() for name in result}
    common.require(all(not any(parent.as_posix().casefold() in keys for parent in Path(name).parents
                               if parent.as_posix() != ".") for name in result), "Qt source parent is a file")
    return result


def tree_names(directory: Path, rows: list[dict]) -> None:
    observed = set()
    for parent, dirs, files in os.walk(common.ordinary(directory), followlinks=False):
        for name in dirs:
            common.ordinary(Path(parent) / name)
        for name in files:
            observed.add(common.ordinary(Path(parent) / name).relative_to(ROOT).as_posix())
    common.require(observed == {row["path"] for row in rows}, "Qt input tree contains missing or additional files")


def write_json(path: Path, value) -> dict:
    return qt_tools.write(path, (json.dumps(value, indent=2) + "\n").encode())


def prepare_source(*, source_kind: str = "public", validate_bytes: bool = True) -> tuple[list[dict], dict, str]:
    common.require(source_kind in SOURCE_INPUTS, "Unreviewed Qt source archive kind")
    source = SOURCE_INPUTS[source_kind]
    raw = qt_tools.capture(source["path"], *source["pin"])
    files = source_files(raw, prefix=source["prefix"])
    common.require(len(files) == 23625 and sum(map(len, files.values())) == 282462567,
                   "Qt 6.12.1 source archive inventory differs")
    config = files[".cmake.conf"].decode("utf-8")
    common.require('set(QT_REPO_MODULE_VERSION "6.12.1")' in config, "Qt source version differs")
    common.ordinary(SOURCE, missing=True)
    if not SOURCE.exists():
        SOURCE.mkdir(parents=True)
        for relative, body in files.items():
            qt_tools.write(SOURCE / relative, body)
    rows = [qt_tools.bytes_pin(SOURCE / relative, body) for relative, body in files.items()]
    tree_names(SOURCE, rows)
    if validate_bytes:
        for row in rows:
            common.require(common.pin(ROOT / row["path"]) == row, "Qt source snapshot differs")
    prerelease = re.search(r'^set\(QT_REPO_MODULE_PRERELEASE_VERSION_SEGMENT "([A-Za-z0-9.]*)"\)', config, re.M)
    common.require(prerelease is not None, "Qt source prerelease field unavailable")
    return rows, qt_tools.bytes_pin(source["path"], raw), prerelease[1]


def settings(build: Path) -> dict[str, str]:
    compiler_bin = common.TOOLCHAIN / "bin"
    flags = " ".join(["--no-default-config", "--target=x86_64-w64-mingw32", "-fno-ident",
                      f"-ffile-prefix-map={build.as_posix()}=/dupez-build",
                      f"-ffile-prefix-map={ROOT.as_posix()}=/dupez-workspace"])
    runtime = "-rtlib=compiler-rt -unwindlib=libunwind -stdlib=libc++ -fuse-ld=lld -Wl,--no-insert-timestamp"
    result = {
        "CMAKE_BUILD_TYPE": "Release", "BUILD_SHARED_LIBS": "ON", "CMAKE_INSTALL_PREFIX": (BASE / "i").as_posix(),
        "CMAKE_MAKE_PROGRAM": NINJA.as_posix(),
        "CMAKE_C_COMPILER": (compiler_bin / "x86_64-w64-mingw32-clang.exe").as_posix(),
        "CMAKE_CXX_COMPILER": (compiler_bin / "x86_64-w64-mingw32-clang++.exe").as_posix(),
        "CMAKE_RC_COMPILER": (compiler_bin / "x86_64-w64-mingw32-windres.exe").as_posix(),
        "CMAKE_AR": (compiler_bin / "llvm-ar.exe").as_posix(),
        "CMAKE_RANLIB": (compiler_bin / "llvm-ranlib.exe").as_posix(),
        "CMAKE_LINKER": (compiler_bin / "ld.lld.exe").as_posix(),
        "CMAKE_STRIP": (compiler_bin / "llvm-strip.exe").as_posix(),
        "CMAKE_OBJCOPY": (compiler_bin / "llvm-objcopy.exe").as_posix(),
        "CMAKE_NM": (compiler_bin / "llvm-nm.exe").as_posix(),
        "CMAKE_TRY_COMPILE_PLATFORM_VARIABLES": ";".join(TRY_COMPILE_VARIABLES),
        "CMAKE_C_FLAGS": flags, "CMAKE_CXX_FLAGS": flags + " -stdlib=libc++",
        "CMAKE_EXE_LINKER_FLAGS": runtime, "CMAKE_SHARED_LINKER_FLAGS": runtime,
        "CMAKE_MODULE_LINKER_FLAGS": runtime, "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
        "CMAKE_FIND_USE_PACKAGE_REGISTRY": "OFF", "CMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY": "OFF",
        "CMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH": "OFF", "CMAKE_FIND_USE_CMAKE_ENVIRONMENT_PATH": "OFF",
        "CMAKE_FIND_USE_CMAKE_SYSTEM_PATH": "OFF", "CMAKE_FIND_USE_PACKAGE_ROOT_PATH": "OFF",
        "CMAKE_PROGRAM_PATH": ";".join([CMAKE.parent.as_posix(), NINJA.parent.as_posix(), compiler_bin.as_posix()]),
        "CMAKE_DISABLE_FIND_PACKAGE_Python3": "ON", "CMAKE_DISABLE_FIND_PACKAGE_Git": "ON",
        "FETCHCONTENT_FULLY_DISCONNECTED": "ON", "FETCHCONTENT_UPDATES_DISCONNECTED": "ON",
        "QT_USE_VCPKG": "OFF", "QT_USE_CCACHE": "OFF", "QT_BUILD_TESTS": "OFF", "QT_BUILD_EXAMPLES": "OFF",
        "QT_BUILD_DOCS": "OFF", "QT_BUILD_BENCHMARKS": "OFF", "QT_QMAKE_TARGET_MKSPEC": "win32-clang-g++",
        # Qt's declared Core PCH supplies qspan.h needed by qthread_win.cpp.
        "BUILD_WITH_PCH": "ON",
    }
    result.update({"FEATURE_" + name: "OFF" for name in OFF_FEATURES})
    return result


def commands(build: Path, *, workers: int = 2) -> list[list[str]]:
    common.require(type(workers) is int and workers in (1, 2), "Unreviewed Qt compiler worker count")
    return [[str(CMAKE), "-S", str(SOURCE), "-B", str(build), "-G", "Ninja",
             *[f"-D{name}={value}" for name, value in settings(build).items()]],
            [str(CMAKE), "--build", str(build), "--target", "Core", "--parallel", str(workers), "--verbose"]]


def normalize(value: str) -> str:
    return value.replace(str(ROOT), "<workspace>").replace(ROOT.as_posix(), "<workspace>").replace("\\", "/")


def run(command: list[str], *, cwd: Path, env: dict, log: Path, timeout: int) -> dict:
    common.require(command[0] == str(CMAKE), "Unreviewed Qt build driver")
    common.ordinary(cwd)
    common.ordinary(log, missing=True)
    with log.open("xb") as stream:
        code = process.run_owned(command, cwd=cwd, env=env, stdout=stream, timeout=timeout)
    return {"command": [normalize(value) for value in command], "cwd": cwd.relative_to(ROOT).as_posix(),
            "timeout_seconds": timeout, "exit_code": code, "log": common.pin(log), "process_ownership": dict(OWNERSHIP)}


def output_rows(build: Path) -> list[dict]:
    rows = []
    for path in sorted(build.rglob("*")):
        common.ordinary(path)
        if path.is_file():
            rows.append(common.pin(path))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-name", required=True, help="Fresh, short workspace build directory name")
    parser.add_argument("--source-kind", choices=tuple(SOURCE_INPUTS), default="public")
    parser.add_argument("--parallel", type=int, choices=(1, 2), default=2, help="Compiler workers per isolated build")
    parser.add_argument("--execute", action="store_true", help="Execute the reviewed Core-only configure/build plan")
    args = parser.parse_args()
    common.require(re.fullmatch(r"[a-z][a-z0-9-]{0,20}", args.run_name), "Unsafe Qt build name")
    destination = common.ordinary(BASE / args.run_name, missing=True)
    common.require(not destination.exists(), "Qt build output already exists")
    destination.mkdir(parents=True)
    build = destination / "b"
    build.mkdir()
    source_rows, archive_row, prerelease = prepare_source(source_kind=args.source_kind, validate_bytes=not args.execute)
    tool_rows = qt_tools.verified_rows()
    if args.execute:
        tree_names(BASE / "tools", tool_rows)
    else:
        qt_tools.verify_tree(tool_rows)
    source_index = write_json(destination / "source-index.json", source_rows)
    tools_index = write_json(destination / "tools-index.json", tool_rows)
    recipes = [common.pin(Path(module.__file__)) for module in (sys.modules[__name__], qt_tools, common, process, corresponding_source)]
    archives = [archive_row, *[dict(path=(BASE / "inputs" / value["name"]).relative_to(ROOT).as_posix(),
                                  size=value["size"], sha256=value["sha256"]) for value in qt_tools.TOOLS.values()]]
    invocation = commands(build, workers=args.parallel)
    plan = {"schema": "dupez.qt-core-native-plan.v1", "source_archive": archive_row,
            "source_index": source_index, "source_files": len(source_rows), "source_patches": [],
            "source_archive_kind": args.source_kind, "source_root_prefix_removed": SOURCE_INPUTS[args.source_kind]["prefix"],
            "staged_bytes_validated_in_plan": not args.execute,
            "all_input_bytes_checked_under_locks_before_execution": True,
            "tools_index": tools_index, "toolchain_inventory": dict(path=common.INVENTORY.relative_to(ROOT).as_posix(),
            size=common.INVENTORY_PIN[0], sha256=common.INVENTORY_PIN[1]), "recipes": recipes,
            "commands": [[normalize(item) for item in command] for command in invocation],
            "settings": {key: normalize(value) for key, value in settings(build).items()},
            "scope": "QtCore only, plus compiler feature probes and generated upstream host build tools",
            "source_version": "6.12.1", "source_prerelease_segment": prerelease,
            "alternative_toolchain": "LLVM-MinGW 23.1.6 UCRT x64; not the retained MSVC ABI",
            "configure_timeout_seconds": 900, "build_timeout_seconds": 3600, "parallel_workers": args.parallel,
            "network_download_steps_requested": False, "network_isolation_claimed": False,
            "application_runtime_tested": False, "compat_runtime_tested": False,
            "retained_binaries_replaced": False, "historical_binary_reproduction_proven": False, "release_approval": False}
    plan_row = write_json(destination / "plan.json", plan)
    if not args.execute:
        print(json.dumps({"plan": plan_row, "executed": False}))
        return 0
    observations = []
    error = None
    outputs = []
    output_index = None
    try:
        extra = [*source_rows, *tool_rows, *archives, *recipes, source_index, tools_index, plan_row]
        with common.held_inputs(extra) as held:
            tree_names(SOURCE, source_rows)
            tree_names(BASE / "tools", tool_rows)
            env = common.closed_environment(destination / "private")
            env["PATH"] = os.pathsep.join([str(CMAKE.parent), str(NINJA.parent), env["PATH"]])
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            for index, command in enumerate(invocation):
                observation = run(command, cwd=build, env=env, log=destination / f"stage-{index}.log",
                                  timeout=(900, 3600)[index])
                observations.append(observation)
                if observation["exit_code"]:
                    break
            tree_names(SOURCE, source_rows)
            tree_names(BASE / "tools", tool_rows)
            plan["held_input_files"] = len(held)
            outputs = output_rows(build)
            output_index = write_json(destination / "output-index.json", outputs)
    except Exception as exception:
        error = {"type": type(exception).__name__, "message": normalize(str(exception))}
    if output_index is None:
        # Failed guard/timeout diagnostics are not verified build outputs.
        outputs = output_rows(build)
        output_index = write_json(destination / "unverified-output-index.json", outputs)
    receipt = {"schema": "dupez.qt-core-native-build.v1", "plan": plan_row, "commands": observations,
               "diagnostic_logs": [common.pin(destination / f"stage-{index}.log") for index in range(2)
                                   if (destination / f"stage-{index}.log").exists()],
               "held_input_files": plan.get("held_input_files"), "outputs": output_index,
               "native_artifacts": [row for row in outputs if Path(row["path"]).suffix.lower() in {".dll", ".exe", ".a"}],
               "source_unchanged_verified": error is None, "guard_error": error,
               "build_success": error is None and len(observations) == 2 and all(row["exit_code"] == 0 for row in observations),
               "application_runtime_tested": False, "compat_runtime_tested": False,
               "retained_binaries_replaced": False, "historical_binary_reproduction_proven": False, "release_approval": False}
    receipt_row = write_json(destination / "receipt.json", receipt)
    print(json.dumps({"receipt": receipt_row, "build_success": receipt["build_success"], "guard_error": error}))
    return 0 if receipt["build_success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
