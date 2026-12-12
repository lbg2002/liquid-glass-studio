"""3.0.1 observations only. No user config, network, Shell or working tree changes."""
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

os.environ['GSETTINGS_BACKEND'] = 'memory'
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name) for name in ('app', 'sdk', 'tests')]
from drop_hub_logic import HubStore, safe_zip_items
from settings_bridge import SettingsBridge, GLib, SCHEMA_ID
from test_agent_sdk import TestSDK
from liquid_island import IslandError


def report(case, **props):
    expected = {
        'P1': {'added':30, 'restored':30, 'original_files':31},
        'P2': {'archived':1, 'skipped':1},
        'P3': {'previous_temp_exists':True, 'restored':1},
        'P4': {'subprocess_calls':4},
        'P5': {'gui':False, 'cli':False, 'unknown_only':False},
        'P6': {'rejected_write_reported_success':False},
        'P8': {'dispatches':0},
        'P9': {'notify_dispatches':1, 'errors':['INVALID_REQUEST']},
        'P10': {'stored':36},
    }
    for key, value in expected[case].items():
        assert props[key] == value, (case,props)
    print(case, json.dumps(props, ensure_ascii=False))


def hub(root):
    store = HubStore(root / 'hub')
    paths = [root / f'item-{i}' for i in range(31)]
    for p in paths:
        p.write_text('demo')
    count = store.add_paths(paths)
    report('P1', added=count, restored=len(HubStore(root / 'hub').items),
           original_files=sum(p.exists() for p in paths))
    selected = store.items[:2]
    Path(selected[0].path).unlink()  # generated fixture only
    skipped = []
    out = safe_zip_items(selected, root / 'out', skipped)
    with ZipFile(out) as archive:
        report('P2', requested=len(selected), skipped=len(skipped), returned_path=bool(out),
               archived=len(archive.namelist()))
    image_store = HubStore(root / 'image')
    write = os.write
    with patch('drop_hub_logic.os.write', side_effect=lambda fd, data:write(fd, data[:6])):
        image = image_store.add_temp_image_bytes(b'GIF89a' + bytes(30))
    report('P10', reported=image.size_bytes, stored=Path(image.path).stat().st_size)
    other = HubStore(root / 'other', max_items=1)
    image = other.add_temp_image_bytes(b'GIF89a' + bytes(30))
    try:
        with patch.object(other, 'save_state', side_effect=OSError('fixture')):
            other.add_text('next')
    except OSError:
        report('P3', previous_temp_exists=Path(image.path).exists(),
               in_memory=len(other.items), restored=len(HubStore(root / 'other').items))
    else:
        raise AssertionError("Expected simulated failure")


def settings():
    bridge = SettingsBridge()
    with patch('settings_bridge.subprocess.run',
               return_value=SimpleNamespace(returncode=0, stdout='State: ACTIVE')) as run:
        bridge.get_extension_infos()
        report('P4', subprocess_calls=run.call_count,
               timeouts=[c.kwargs['timeout'] for c in run.call_args_list])
    schema = bridge.schema_source.lookup(SCHEMA_ID, False)
    cli = runpy.run_path(str(ROOT / 'bin/liquid-ctl'))
    k = 'island-weather-source'
    gui = bridge.import_config_json(json.dumps({k:'unknown'}))
    try:
        cli['apply_settings'](bridge.settings, schema, GLib, {k:'unknown'}, dry_run=True)
        accepted = True
    except ValueError:
        accepted = False
    report('P5', gui=gui, stored=bridge.settings.get_string(k), cli=accepted,
           unknown_only=bridge.import_config_json('{"future-option":true}'))
    before = bridge.settings.get_boolean('island-enabled')
    fake = SimpleNamespace(delay=lambda:None, revert=lambda:None, set_value=lambda *_:False)
    with patch('settings_bridge.Gio.Settings.new_full',return_value=fake):
        ok = bridge.import_config_json(json.dumps({'island-enabled':not before}))
    report('P6', rejected_write_reported_success=ok)


def sdk():
    case = TestSDK()
    try:
        case.setUp()
        session = case.session('display','interact')
        try:
            session.card('X'*81, [{'type':'button','id':'ok','label':'OK'}])
        except IslandError:
            pass
        sent = len(case.t.calls)
        report('P8', dispatches=sent)
        case.tick += 1
        codes = []
        for title in ('', 'Valid title'):
            try:
                session.notify(title)
            except IslandError as exc:
                codes.append(exc.code)
        report('P9', errors=codes, notify_dispatches=len(case.t.calls)-sent)
    finally:
        case.doCleanups()


if __name__ == '__main__':
    with TemporaryDirectory() as temp:
        hub(Path(temp))
    settings()
    sdk()
