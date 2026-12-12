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
                       Gtk=SimpleNamespace(ApplicationWindow=object, Application=object, Label=Mock(), Separator=Mock()),
                       Pango=Mock(), GLibUnix=Mock())
with patch.dict(sys.modules, {'gi':Mock(), 'gi.repository':repo, 'cairo':Mock(),
                             'drop_hub_dnd':Mock(), 'drop_hub_reveal':Mock()}):
    from drop_hub import DropHubWindow

with TemporaryDirectory() as root:
    win = DropHubWindow.__new__(DropHubWindow)
    win.store = HubStore(Path(root)/'store')
    win._collection = set()
    win._expanded = win._pinned = True
    win._menu_open = win._pointer_in_drawer = win._dialog_open = win._drag_out_active = False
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

with TemporaryDirectory() as root:
    from gi.repository import Gio
    song = Path(root)/'爱在西元前.mp3'
    song.write_bytes(b'test')
    doc = Path(root)/'文档名称很长时应该保留扩展名的示例.pdf'
    doc.write_bytes(b'pdf')
    assert Gio.content_type_guess(song.name,None)[0] == 'audio/mpeg'
    assert Gio.content_type_guess(doc.name,None)[0] == 'application/pdf'
    win = DropHubWindow.__new__(DropHubWindow)
    win.store = HubStore(Path(root)/'hub')
    win.store.add_paths([str(song),str(doc)])
    win._rows = [(i,Mock()) for i in win.store.items]
    win._sync_selection = Mock()
    win._open_path = Mock()
    for item in win.store.items:
        win._on_item_toggled(item.id, True)
    win._open_path.assert_not_called()
    assert len(win._drag_items(win.store.items[0].id)) == 2
    win._make_menu = Mock(return_value=(Mock(),Mock()))
    win._action = Mock()
    win._item_menu(Mock(),win.store.items[-1])
    actions = {args.args[2]:args.args[3] for args in win._action.call_args_list}
    assert set(actions) == {'打开','打开所在文件夹','复制路径','固定','移出中转站'}
    actions['打开']()
    win._open_path.assert_called_once_with(str(song))
    win._pinned = win._drag_over = win._drag_out_active = win._dialog_open = False
    win._collapse_timer_id = 0
    win._menu_open = True
    win._schedule_collapse(100)
    assert not win._collapse_timer_id
print('HUB_TILE_ACTIONS_OK')

# The drop surface must be active immediately, even while the child slides in.
for dragging, animations, duration in [(False, True, 230), (True, True, 165), (True, False, 0)]:
    win = Mock(_expanded=False, _drag_over=dragging, _hover_expand_id=0,
               _settings=None, _pinned=False)
    win.get_settings.return_value.get_property.return_value = animations
    win.store.expire_copies.return_value = False
    DropHubWindow.set_expanded(win, True)
    win._reveal.set_transition_duration.assert_called_once_with(duration)
    win._reveal.set_reveal_child.assert_called_once_with(True)
    win._update_input_region.assert_called_once()
    DropHubWindow.set_expanded(win, False)
    win._reveal.set_transition_duration.assert_called_with(165 if animations else 0)
    win._reveal.set_reveal_child.assert_called_with(False)
print('HUB_REVEAL_TIMING_OK')
