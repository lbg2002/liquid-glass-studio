import sys
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from drop_hub_logic import HubStore, export_files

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
    assert export_files([src], base, 'paper') == 1
    src.write_text('two')
    assert export_files([src], base, 'paper') == 0
    assert (base/'paper-001.md').read_text() == 'one'
    assert src.read_text() == 'two'
print('HUB_PINS_OK')
