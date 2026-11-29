"""Compile the pinned WinDivert user-mode source without loading any DLL or driver."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'build/windivert-native-rebuild-20261124'
sys.path.insert(0, str(ROOT))
from scripts.native_rebuild import build_clumsy, common

VERSION = '2.2.2'
COMMIT = '1789526ecfb9ff5397c94f9f54c1a3dc2fb60440'
ARCHIVE = {
    'path': 'build/windivert-native-rebuild-20261124/research/WinDivert-' + VERSION + '-' + COMMIT + '.zip',
    'size': 203965,
    'sha256': '25054821d47ec0ef2227c79f3d6688a3a11d6a128d8f103710d1022e92ea1054',
}
SOURCE_NAMES = (
    'LICENSE', 'README', 'VERSION', 'mingw-build.sh',
    'dll/windivert.c', 'dll/windivert.def', 'dll/windivert_hash.c',
    'dll/windivert_helper.c', 'dll/windivert_shared.c',
    'include/windivert.h', 'include/windivert_device.h',
)
UPSTREAM_RECIPE_SHA256 = '419714edf46265449d7b620489511ae128a182c003f87e7bac81815492a2b558'


def captured() -> bytes:
    """Return the same bounded, hashed bytes that will be parsed and staged."""
    path = common.ordinary(ROOT / ARCHIVE['path'])
    common.require(type(ARCHIVE['size']) is int and 0 < ARCHIVE['size'] <= 1024 * 1024,
                   'Archive size is not reviewed')
    common.require(path.stat().st_size == ARCHIVE['size'], 'Archive pin differs')
    with path.open('rb') as stream:
        raw = stream.read(ARCHIVE['size'] + 1)
    common.require(len(raw) == ARCHIVE['size'] and hashlib.sha256(raw).hexdigest() == ARCHIVE['sha256'],
                   'Archive pin differs')
    return raw


def selected_sources(raw: bytes) -> dict[str, bytes]:
    files = build_clumsy.members(raw)
    prefix = 'WinDivert-' + COMMIT + '/'
    common.require(all(name.startswith(prefix) for name in files), 'Source archive root differs')
    common.require(all(prefix + name in files for name in SOURCE_NAMES), 'Required DLL input missing')
    selected = {name: files[prefix + name] for name in SOURCE_NAMES}
    common.require(hashlib.sha256(selected['mingw-build.sh']).hexdigest() == UPSTREAM_RECIPE_SHA256,
                   'Upstream build recipe differs')
    common.require(selected['VERSION'].strip() == VERSION.encode('ascii'), 'Source version differs')
    declared_exports(selected['dll/windivert.def'])
    return selected


def declared_exports(raw: bytes) -> list[str]:
    # Only names from the reviewed .def grammar; never linker directives/aliases.
    lines = [line.strip() for line in raw.decode('ascii').splitlines() if line.strip()]
    common.require(lines[:2] == ['LIBRARY WinDivert', 'EXPORTS'], 'DLL definition header differs')
    names = lines[2:]
    common.require(len(names) == 30 and len(set(names)) == 30
                   and all(re.fullmatch(r'WinDivert[A-Za-z0-9]+', name) for name in names),
                   'DLL export declaration differs')
    return names


def write(path: Path, raw: bytes) -> dict:
    common.ordinary(path, missing=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(raw)
    return {'path': path.relative_to(ROOT).as_posix(), 'size': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest()}


def compiler_arguments(source: Path, output: Path) -> tuple[list[str], list[str]]:
    """Translate only the x64 DLL portion of upstream mingw-build.sh."""
    compile_args = ['--no-default-config', '-fno-ident', '-Wall', '-Wno-pointer-to-int-cast', '-Os',
                    '-mllvm', '-disable-loop-idiom-memcpy',
                    '-ffile-prefix-map=' + str(source) + '=windivert-source',
                    '-include', 'stddef.h', '-I', str(source / 'include'), '-c', str(source / 'dll/windivert.c'),
                    '-o', str(output / 'windivert.o')]
    link_args = ['--no-default-config', '-shared', '-fuse-ld=lld',
                 '-Wl,--enable-stdcall-fixup,--entry=WinDivertDllEntry,--no-insert-timestamp,--strip-all',
                 str(output / 'windivert.o'), str(source / 'dll/windivert.def'),
                 '-nostdlib', '-lkernel32', '-ladvapi32', '-o', str(output / 'WinDivert-rebuilt.dll')]
    return compile_args, link_args


def build(output: Path, *, run: str) -> dict:
    # Fail before tool execution on archive/selection errors. No upstream script
    # is run: its sample programs, driver copy and install stages are out of scope.
    selected = selected_sources(captured())
    source = output / 'source'
    staged = [write(source / name, raw) for name, raw in selected.items()]
    extra = [common.pin(Path(__file__)), common.pin(Path(build_clumsy.__file__)), ARCHIVE, *staged]
    environment = common.closed_environment(output / 'private')
    compile_args, link_args = compiler_arguments(source, output)
    commands, objects, binary_pin, failure = [], [], None, None
    with common.held_inputs(extra) as held, ExitStack() as outputs:
        inventory_pin = next(row for row in held if row['path'] == common.INVENTORY.relative_to(ROOT).as_posix())
        command = common.run_tool('x86_64-w64-mingw32-clang.exe', ['--no-default-config', '--version'],
                                  cwd=output, env=environment, log=output / 'compiler-version.log')
        commands.append(command)
        if command['exit_code']:
            failure = 'compiler version'
        if failure is None:
            command = common.run_tool('x86_64-w64-mingw32-clang.exe', compile_args,
                                      cwd=source, env=environment, log=output / 'compile.log')
            commands.append(command)
            if command['exit_code']:
                failure = 'compile'
        if failure is None:
            objects = [common.pin(output / 'windivert.o')]
            outputs.enter_context(common.held_file(objects[0]))
            command = common.run_tool('x86_64-w64-mingw32-clang.exe', link_args,
                                      cwd=source, env=environment, log=output / 'link.log')
            commands.append(command)
            if command['exit_code']:
                failure = 'link'
        if failure is None:
            binary_pin = common.pin(output / 'WinDivert-rebuilt.dll')
            outputs.enter_context(common.held_file(binary_pin))
            command = common.run_tool('llvm-readobj.exe',
                                      ['--file-headers', '--coff-exports', '--coff-imports',
                                       str(output / 'WinDivert-rebuilt.dll')],
                                      cwd=output, env=environment, log=output / 'pe-inspection.log')
            commands.append(command)
            if command['exit_code']:
                failure = 'data-only PE inspection'
    return {
        'schema': 'dupez.windivert-native-compilation.v1', 'observed_on': '2026-11-24',
        'version': VERSION, 'upstream_commit': COMMIT, 'run': run,
        'source_modified': False, 'source_inputs_staged': len(staged),
        'source_files_attempted': sum('-c' in row['command'] for row in commands),
        'source_files_compiled': sum('-c' in row['command'] and row['exit_code'] == 0 for row in commands),
        'declared_exports': declared_exports(selected['dll/windivert.def']),
        'input_archive': ARCHIVE, 'source_and_recipe_inputs': extra,
        'toolchain_inventory': inventory_pin, 'held_input_count': len(held),
        'native_guard_dependencies': [row for row in held if row['path'].startswith('scripts/native_rebuild/')
                                     and row['path'].endswith('.py')],
        'commands': commands, 'failure': failure, 'binary': binary_pin,
        'linked_objects': objects, 'native_application_executed': False,
        'dll_loaded': False, 'driver_built_or_loaded': False, 'compat_runtime_tested': False,
        'canonical_runtime_replaced': False, 'release_approval': False,
        'child_environment_policy': {'inherited_credentials': False,
                                     'system_and_private_toolchain_path_only': True,
                                     'direct_clang_default_configs_disabled': True},
        'recipe_adaptations': [
            'Windows LLVM-MinGW/LLD replaces the upstream Linux GCC/MinGW route.',
            'Forced inclusion of the private toolchain stddef.h supplies the standard offsetof macro omitted by upstream source.',
            'Disable LLVM loop-to-memcpy recognition so upstream copy loops stay inline without adding a CRT dependency.',
            'Explicit LLD avoids the toolchain POSIX ld wrapper; linker --strip-all replaces the separate strip command.',
            'Timestamp suppression and source-prefix mapping allow fresh-directory byte comparisons.',
            'Only the single DLL translation unit and its included C files/headers are compiled; no sample, driver or test program.',
        ],
        'gaps': [
            'User-mode source-build feasibility only; the managed runtime uses the separately verified official 2.2.2 release bytes.',
            'Compilation does not reconstruct or establish safety of the official kernel driver.',
            'Original binary reproduction, runtime compatibility and driver signing remain unverified.',
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True)
    args = parser.parse_args()
    common.require(re.fullmatch(r'[a-z0-9-]{1,40}', args.run), 'Invalid run name')
    output = common.ordinary(BASE / args.run, missing=True)
    output.mkdir(parents=True)
    receipt = build(output, run=args.run)
    write(output / 'receipt.json', (json.dumps(receipt, indent=2) + '\n').encode())
    print(json.dumps({'failure': receipt['failure'], 'binary': receipt['binary']}))
    return 1 if receipt['failure'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
