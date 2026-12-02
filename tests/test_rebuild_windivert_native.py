"""Inert controls for the user-mode-only WinDivert source build and notice delivery."""
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest

from scripts.native_rebuild import build_windivert as recipe
from scripts import license_payload


def definition():
    return ('LIBRARY WinDivert\nEXPORTS\n' + '\n'.join('WinDivertExport' + str(i) for i in range(30))).encode()


def archive(monkeypatch, *, omit=None, extra=None, version=None):
    bodies = {name: b'fixture source' for name in recipe.SOURCE_NAMES}
    bodies['dll/windivert.def'] = definition()
    bodies['VERSION'] = version if version is not None else (recipe.VERSION + '\n').encode()
    monkeypatch.setattr(recipe, 'UPSTREAM_RECIPE_SHA256', hashlib.sha256(bodies['mingw-build.sh']).hexdigest())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as output:
        for name, body in bodies.items():
            if name != omit:
                output.writestr('WinDivert-' + recipe.COMMIT + '/' + name, body)
        if extra:
            output.writestr(extra, b'additional data')
    return buffer.getvalue(), bodies


def test_selection_copies_only_dll_inputs_and_retains_source_bytes(monkeypatch):
    raw, expected = archive(monkeypatch, extra='WinDivert-' + recipe.COMMIT + '/sys/windivert.c')
    selected = recipe.selected_sources(raw)
    assert selected == expected
    assert not any(name.startswith(('sys/', 'examples/', 'test/')) for name in selected)


@pytest.mark.parametrize('missing', ['dll/windivert_hash.c', 'include/windivert_device.h', 'mingw-build.sh'])
def test_missing_transitive_dll_source_is_rejected(monkeypatch, missing):
    raw, _ = archive(monkeypatch, omit=missing)
    with pytest.raises(ValueError, match='Required DLL input missing'):
        recipe.selected_sources(raw)


def test_unrelated_archive_root_is_rejected(monkeypatch):
    raw, _ = archive(monkeypatch, extra='other/include.h')
    with pytest.raises(ValueError, match='root differs'):
        recipe.selected_sources(raw)


def test_wrong_version_is_rejected(monkeypatch):
    raw, _ = archive(monkeypatch, version=b'2.2.0\n')
    with pytest.raises(ValueError, match='version differs'):
        recipe.selected_sources(raw)


def test_unreviewed_upstream_recipe_is_rejected(monkeypatch):
    raw, _ = archive(monkeypatch)
    monkeypatch.setattr(recipe, 'UPSTREAM_RECIPE_SHA256', '0' * 64)
    with pytest.raises(ValueError, match='recipe differs'):
        recipe.selected_sources(raw)


@pytest.mark.parametrize('raw', [
    b'LIBRARY Other\nEXPORTS\n', b'LIBRARY WinDivert\nEXPORTS\n',
    definition().replace(b'WinDivertExport0', b'WinDivertExport1'),
    definition().replace(b'WinDivertExport0', b'WinDivertExport0=ArbitraryAlias'),
    definition().replace(b'WinDivertExport0', b'WinDivertExport0 @1 NONAME'),
])
def test_unreviewed_definition_directives_or_export_sets_rejected(raw):
    with pytest.raises(ValueError, match='DLL'):
        recipe.declared_exports(raw)


def test_bad_archive_digest_stops_before_any_tool(tmp_path, monkeypatch):
    monkeypatch.setattr(recipe, 'ROOT', tmp_path)
    monkeypatch.setattr(recipe.common, 'ROOT', tmp_path)
    raw = b'unreviewed archive'
    (tmp_path / 'source.zip').write_bytes(raw)
    monkeypatch.setattr(recipe, 'ARCHIVE', {'path': 'source.zip', 'size': len(raw), 'sha256': '0' * 64})
    monkeypatch.setattr(recipe.common, 'run_tool', lambda *a, **kw: pytest.fail('compiler must not start'))
    with pytest.raises(ValueError, match='Archive pin differs'):
        recipe.build(tmp_path / 'output', run='inert')


def test_source_capture_returns_independently_verified_snapshot(tmp_path, monkeypatch):
    raw = b'verified archive snapshot'
    path = tmp_path / 'source.zip'
    path.write_bytes(raw)
    monkeypatch.setattr(recipe, 'ROOT', tmp_path)
    monkeypatch.setattr(recipe.common, 'ROOT', tmp_path)
    monkeypatch.setattr(recipe, 'ARCHIVE', {'path': 'source.zip', 'size': len(raw),
                                          'sha256': hashlib.sha256(raw).hexdigest()})
    captured = recipe.captured()
    path.write_bytes(b'different bytes')
    assert captured == raw
    with pytest.raises(ValueError, match='Archive pin differs'):
        recipe.captured()


@pytest.mark.parametrize('fail_stage,expected', [(None, 4), ('compiler-version.log', 1),
                                              ('compile.log', 2), ('link.log', 3), ('pe-inspection.log', 4)])
def test_only_guarded_compile_link_and_data_inspection_are_launched(tmp_path, monkeypatch, fail_stage, expected):
    raw, selected = archive(monkeypatch)
    monkeypatch.setattr(recipe, 'ROOT', tmp_path)
    monkeypatch.setattr(recipe.common, 'ROOT', tmp_path)
    monkeypatch.setattr(recipe.common, 'INVENTORY', tmp_path / 'inventory.json')
    monkeypatch.setattr(recipe, 'captured', lambda: raw)
    monkeypatch.setattr(recipe.common, 'closed_environment', lambda _: {'CLOSED': 'test'})
    output = tmp_path / 'output'
    output.mkdir()
    real_pin = recipe.common.pin
    def pin(path):
        if path.is_relative_to(tmp_path):
            return real_pin(path)
        return {'path': 'scripts/native_rebuild/' + path.name, 'size': 1, 'sha256': '0' * 64}
    monkeypatch.setattr(recipe.common, 'pin', pin)
    active, locked, launched = [], set(), []
    @contextmanager
    def held_inputs(rows):
        for row in rows:
            if '/source/' in row['path']:
                assert real_pin(tmp_path / row['path']) == row
        active.append(True)
        yield [*rows, {'path': 'inventory.json', 'size': 1, 'sha256': '0' * 64}]
        active.clear()
    @contextmanager
    def held_file(row):
        assert real_pin(tmp_path / row['path']) == row
        locked.add(row['path'])
        yield tmp_path / row['path']
        locked.remove(row['path'])
    def tool(name, args, *, cwd, env, log):
        assert active and env == {'CLOSED': 'test'}
        assert name in {'x86_64-w64-mingw32-clang.exe', 'llvm-readobj.exe'}
        assert not any('.sys' in arg or 'rundll32' in arg for arg in args)
        if log.name == 'compile.log':
            assert args[args.index('-include') + 1] == 'stddef.h'
            assert args[args.index('-mllvm') + 1] == '-disable-loop-idiom-memcpy'
        if log.name == 'link.log':
            assert 'output/windivert.o' in locked
            assert '-nostdlib' in args and '-lkernel32' in args and '-ladvapi32' in args
            assert '-fuse-ld=lld' in args and '-shared' in args
        if log.name == 'pe-inspection.log':
            assert 'output/WinDivert-rebuilt.dll' in locked
        failed = log.name == fail_stage
        if not failed and '-o' in args:
            Path(args[args.index('-o') + 1]).write_bytes(b'inert output')
        launched.append(log.name)
        return {'command': [name, *args], 'exit_code': 1 if failed else 0}
    monkeypatch.setattr(recipe.common, 'held_inputs', held_inputs)
    monkeypatch.setattr(recipe.common, 'held_file', held_file)
    monkeypatch.setattr(recipe.common, 'run_tool', tool)
    receipt = recipe.build(output, run='inert')
    assert len(launched) == expected
    assert bool(receipt['failure']) == bool(fail_stage)
    assert receipt['source_inputs_staged'] == len(selected)
    assert receipt['source_files_attempted'] == (0 if fail_stage == 'compiler-version.log' else 1)
    assert receipt['source_files_compiled'] == (0 if fail_stage in {'compiler-version.log', 'compile.log'} else 1)
    for key in ('native_application_executed', 'dll_loaded', 'driver_built_or_loaded',
                'compat_runtime_tested', 'canonical_runtime_replaced', 'release_approval'):
        assert receipt[key] is False


def test_notice_is_in_actual_inventory_and_generated_notice_text():
    root = Path(__file__).resolve().parents[1]
    inventory = license_payload._load_inventory(root, root / 'packaging/third-party-components.json')
    component = next(row for row in inventory['additional_components'] if row['id'] == 'windivert')
    source = 'packaging/licenses/WinDivert-xxHash-NOTICE.txt'
    assert source in component['source']['paths']
    records = []
    license_payload._append_document_records(
        records, component_id='windivert', component=component,
        documents=license_payload._repository_documents(root, component['source']['paths']))
    emitted = license_payload._build_notice_text(records)
    row = next(row for row in records if row['source'] == 'repository:' + source)
    assert 'Copyright (C) 2012-2016, Yann Collet' in row['text']
    assert 'Redistributions in binary form must reproduce' in row['text']
    assert row['text'].strip() in emitted
    assert row['source_sha256'] in emitted
    assert json.dumps(records)  # Records are suitable for the public JSON payload.


def test_managed_pair_source_recipe_and_both_delivery_manifests_select_one_release():
    root = Path(__file__).resolve().parents[1]
    provenance = json.loads((root / 'packaging/binary-provenance.json').read_text())
    pair = [row for row in provenance['artifacts']
            if row['path'] in {'app/firewall/WinDivert.dll', 'app/firewall/WinDivert64.sys'}]
    assert len(pair) == 2
    fields = ('version', 'source_commit', 'source', 'release_asset', 'release_asset_sha256')
    assert all(pair[0][key] == pair[1][key] for key in fields)
    assert pair[0]['version'] == recipe.VERSION == '2.2.2'
    assert pair[0]['source_commit'] == recipe.COMMIT
    assert pair[0]['source'] == 'https://github.com/basil00/WinDivert/releases/tag/v' + recipe.VERSION
    inventory = license_payload._load_inventory(root, root / 'packaging/third-party-components.json')
    component = next(row for row in inventory['additional_components'] if row['id'] == 'windivert')
    assert component['version'] == recipe.VERSION and component['homepage'] == pair[0]['source']
    assert 'packaging/licenses/WinDivert-LICENSE.txt' in component['source']['paths']
    for relative in ('packaging/source-inputs.json', 'packaging/engineering-source-inputs.json'):
        manifest = json.loads((root / relative).read_text())
        item = next(row for row in manifest['components'] if row['id'] == 'windivert')
        assert item['version'] == recipe.VERSION
        assert len(item['artifacts']) == 1
        artifact = item['artifacts'][0]
        assert artifact['filename'] == Path(recipe.ARCHIVE['path']).name
        assert artifact['url'] == 'https://codeload.github.com/basil00/WinDivert/zip/' + recipe.COMMIT
        assert all(artifact[key] == recipe.ARCHIVE[key] for key in ('size', 'sha256'))
