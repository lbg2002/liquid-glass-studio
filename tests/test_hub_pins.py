import sys
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from drop_hub_logic import HubStore, build_drag_payloads

with TemporaryDirectory() as directory:
    base = Path(directory)
    hub = HubStore(base / 'hub', 2)
    a = hub.add_text('keep')
    assert hub.toggle_pin(a.id)
    hub.add_text('old')
    hub.add_text('new')
    assert [x.text for x in hub.items] == ['keep', 'new']
    hub.clear_unpinned()
    hub.cleanup()
    restored = HubStore(base / 'hub')
    assert len(restored.items) == 1 and restored.items[0].pinned
    src = base / 'test.md'
    src.write_text('one')
    restored.add_paths([src, src])
    f = next(i for i in restored.items if i.path)
    restored.set_selected(a.id, True)
    assert restored.get_drag_items(None, {f.id}) == [f]
    assert not restored.get_drag_items(a.id, {f.id})
    assert not restored.get_drag_items(None, set())
    src.write_text('latest')
    assert build_drag_payloads([f])['uris'] == [src.as_uri()]
    assert sorted(x.name for x in restored.temp_dir.iterdir()) == ['state.json']
    restored.remove_ids([f.id])
    assert src.read_text() == 'latest'
print('HUB_PINS_OK')

from drop_hub_logic import duplicates
with TemporaryDirectory() as directory:
    base = Path(directory)
    hub = HubStore(base / 'hub')
    for name, data in [('a','one'),('b','one'),('c','two')]:
        (base/name).write_text(data)
        hub.add_paths([base/name])
    assert {i.title for i in hub.items if i.id in duplicates(hub.items)} == {'a','b'}
    hub.toggle_pin(hub.add_text('pinned').id)
    note = hub.add_text('temporary')
    assert hub.expire_copies(1, note.added_at + 3600) == 1
    assert len(hub.items) == 4 and (base/'a').read_text() == 'one'
print('HUB_EXPIRY_DUPLICATES_OK')
