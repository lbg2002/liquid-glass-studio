"""Exercise DropHubWindow event methods without GTK or the user's desktop."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'app'))
from drop_hub_logic import HubStore

fake_glib = Mock()
fake_glib.get_monotonic_time.return_value = 1000000
fake_glib.timeout_add.return_value = 1
repo = SimpleNamespace(Gdk=Mock(), GdkPixbuf=Mock(), Gio=Mock(), GLib=fake_glib,
                       Gtk=SimpleNamespace(ApplicationWindow=object, Application=object),
                       Pango=Mock(), GLibUnix=Mock())
with patch.dict(sys.modules, {'gi':Mock(), 'gi.repository':repo, 'cairo':Mock(),
                             'drop_hub_dnd':Mock(), 'drop_hub_reveal':Mock()}):
    from drop_hub import DropHubWindow

with TemporaryDirectory() as root:
    win = DropHubWindow.__new__(DropHubWindow)
    win.store = HubStore(Path(root)/'store')
    win._collection = set()
    win._expanded = win._pinned = True
    win._pointer_in_drawer = win._dialog_open = win._drag_out_active = False
    win._status_timer_id = win._collapse_timer_id = 0
    for name in ('_drawer', '_handle', '_search', '_kind', '_status_lbl', '_set_status',
                 '_filter_rows', '_rebuild_list', 'set_expanded', '_sync_handle_visibility_mode',
                 '_sync_selection'):
        setattr(win, name, Mock())
    paths = [os.path.join(root, str(n)) for n in range(4)]
    for path in paths:
        Path(path).write_text('original')
    win.store.add_paths(paths[:1])
    for path in (paths[1], paths[2], paths[1]):
        win._on_dnd_hover(True)
        assert win._on_drop_paths([path]) == 1
        win._on_dnd_hover(False)
        assert not win._collapse_timer_id
    assert {i.path for i in win.store.items if i.id in win._collection} == set(paths[1:3])
    win._kind.set_selected.assert_called_with(7)
    win._pinned = False
    win._on_dnd_hover(True)
    win._on_drop_paths(paths[3:])
    win._on_dnd_hover(False)
    win._on_dnd_hover(False)
    assert fake_glib.timeout_add.call_args.args[0] == 1200
    win._on_drawer_enter()
    assert not win._collapse_timer_id
    fake_glib.get_monotonic_time.return_value = 1400000
    win._on_drawer_leave()
    assert fake_glib.timeout_add.call_args.args[0] == 800
    win._auto_remove = True
    win._on_drag_out_state(False, [win.store.items[0].id], True)
    assert len(win.store.items) == 4 and fake_glib.timeout_add.call_args.args[0] == 1600
print('HUB_COLLECTION_TIMING_OK')
