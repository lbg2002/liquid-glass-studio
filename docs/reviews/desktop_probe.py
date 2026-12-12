"""3.0.1 observations only. No user config, network, Shell or working tree changes."""
import json
import os
from pathlib import Path
import runpy
import subprocess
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
from test_maintenance import TestMaintenance
from test_agent_sdk import TestSDK
from liquid_island import IslandError


def report(case, **props):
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
    out = safe_zip_items(selected, root / 'out')
    with ZipFile(out) as archive:
        report('P2', requested=len(selected), returned_path=bool(out),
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
    with patch.object(bridge, 'settings', SimpleNamespace(set_value=lambda *_: False)):
        ok = bridge.import_config_json(json.dumps({'island-enabled':not before}))
    report('P6', rejected_write_reported_success=ok)


def worker():
    case = TestMaintenance()
    try:
        case.setUp()
        m = case.m
        m.stage()
        def launch(args, **kwargs):
            assert 'ui-worker' in args
            raise OSError('simulated launch failure')

        # Only the maintenance module gets the fake process launcher.
        fake = SimpleNamespace(run=subprocess.run, Popen=launch, PIPE=subprocess.PIPE,
                               DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired)
        with patch('liquid_island.maintenance.subprocess', fake):
            try:
                m.launch_ui('apply', case.new)
            except OSError:
                report('P7', pending=m.last_result().get('pending'),
                       phase=m.status()['state']['phase'], head_unchanged=case.git('rev-parse','HEAD')==case.old)
    finally:
        case.doCleanups()


def sdk():
    case = TestSDK()
    try:
        case.setUp()
        session = case.session('display','interact')
        session.card('X'*81, [{'type':'button','id':'ok','label':'OK'}])
        report('P8', sent_title_length=len(case.t.calls[0][0]['title']))
        case.tick += 1
        codes = []
        for title in ('', 'Valid title'):
            try:
                session.notify(title)
            except IslandError as exc:
                codes.append(exc.code)
        report('P9', errors=codes, notify_dispatches=len(case.t.calls)-1)
    finally:
        case.doCleanups()


if __name__ == '__main__':
    with TemporaryDirectory() as temp:
        hub(Path(temp))
    settings()
    worker()
    sdk()
