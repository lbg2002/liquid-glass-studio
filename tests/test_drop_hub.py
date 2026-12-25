import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'app'))

from drop_hub_dnd import DROP_MIMES, DROP_TYPES, IMAGE_MAX_BYTES, DropHubDndController, Gdk, Gio, GLib, Gtk
from drop_hub_logic import (
    TEXT_MAX_BYTES,
    HubItem,
    HubStore,
    build_drag_payloads,
    compute_window_geometry,
    decode_drop_bytes,
    format_size,
    parse_uri_list,
    safe_zip_items,
    short_hub_title,
)


VALID_PNG = b'\x89PNG\r\n\x1a\n1234'
VALID_JPEG = b'\xff\xd8\xff\xe0jpeg bytes'


class DropHubLogicTests(unittest.TestCase):
    def test_compact_title_preserves_unicode_and_original_name(self):
        full = '硕士学位论文最终修改版本.docx'
        self.assertEqual(short_hub_title(full), '硕士学位论文最终修…')
        self.assertEqual(short_hub_title('report.pdf'), 'report.pdf')
        self.assertEqual(short_hub_title('e\u0301' * 12, 3), 'e\u0301e\u0301…')
        self.assertEqual(short_hub_title('👩\u200d💻' * 4, 2), '👩\u200d💻…')
        self.assertEqual(short_hub_title('🇨🇳' * 4, 2), '🇨🇳…')
        self.assertEqual(short_hub_title('a\nb'), 'a b')
        self.assertEqual(short_hub_title('a\udcffb'), 'a?b')

    def test_store_add_dedup_select_and_cleanup(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            f1 = td_path / 'report.pdf'
            f2 = td_path / 'shot.png'
            f1.write_bytes(b'%PDF-1.4\nhello')
            f2.write_bytes(b'\x89PNG\r\n\x1a\n')

            store = HubStore(td_path / 'temp')
            added = store.add_paths([str(f1), str(f2), str(f1), str(td_path / 'missing.txt')])
            self.assertEqual(added, 2)
            self.assertEqual(len(store.items), 2)
            self.assertEqual(store.items[0].kind, 'image')
            self.assertEqual(store.items[1].kind, 'file')

            temp_item = store.add_temp_image_bytes(VALID_PNG, 'clip')
            self.assertIsNotNone(temp_item)
            self.assertTrue(Path(temp_item.path).is_file())
            self.assertIsNone(store.add_temp_image_bytes(b'not-an-image', 'bad'))

            text_item = store.add_text('你好，中转站\n第二行')
            self.assertIsNotNone(text_item)
            self.assertIsNone(store.add_text('你好，中转站\n第二行'))

            # Single vs multi-select batch drag resolution & deferred temp unlink
            store.set_selected(f1_id := next(i.id for i in store.items if i.title == 'report.pdf'), True)
            store.set_selected(f2_id := next(i.id for i in store.items if i.title == 'shot.png'), True)
            drag_batch = store.get_drag_items(f1_id)
            self.assertEqual({x.id for x in drag_batch}, {f1_id, f2_id})
            drag_single = store.get_drag_items(text_item.id)
            self.assertEqual([x.id for x in drag_single], [text_item.id])

            # Deferred temp cleanup keeps exported temp file alive until cleanup()
            store.remove_ids([temp_item.id], keep_temp_until_cleanup=True)
            self.assertTrue(Path(temp_item.path).exists())
            store.remove_ids([f1_id])
            self.assertTrue(f1.exists())

            store.cleanup()
            self.assertFalse(Path(temp_item.path).exists())
            self.assertEqual(len(store.items), 0)
            self.assertFalse(store.temp_dir.exists())
            self.assertTrue(f2.is_file())

    def test_state_reload_validates_records_and_preserves_staged_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder = root / 'project' / 'folder'
            folder.mkdir(parents=True)
            lost = root / 'lost.txt'
            lost.touch()
            store = HubStore(root / 'staging')
            self.assertEqual(store.add_paths([str(folder), str(lost), 'bad\x00path']), 2)
            folder_item = store.items[1]
            self.assertEqual((folder_item.kind, folder_item.is_dir, folder_item.source_dir),
                             ('folder', True, 'project'))
            self.assertEqual(format_size(0, kind='folder'), format_size(0, True))
            self.assertEqual(HubItem('old', 'file', 'folder', is_dir=True).kind, 'folder')
            image = store.add_temp_image_bytes(VALID_PNG)
            text = store.add_text('remember this')
            self.assertEqual(text.source_dir, '')
            self.assertTrue(store.toggle_selected(text.id))
            lost.unlink()

            state = store.temp_dir / 'state.json'
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o600)
            records = json.loads(state.read_text())
            records.extend([
                None,
                {'id': 'bad-path', 'kind': 'image', 'title': '', 'path': 42},
                {'id': 'nul-path', 'kind': 'file', 'title': '', 'path': '/bad\x00path'},
                {'id': 'bad-kind', 'kind': [], 'title': ''},
                {'id': 'bad-title', 'kind': 'text', 'title': [], 'text': 'invalid'},
            ])
            state.write_text(json.dumps(records))
            restored = HubStore(store.temp_dir)
            self.assertEqual([item.id for item in restored.items], [text.id, image.id, folder_item.id])
            self.assertEqual(restored.items[1].source_dir, image.source_dir)
            self.assertEqual(restored.selected_count(), 1)
            self.assertEqual(Path(image.path).read_bytes(), VALID_PNG)
            restored.select_all(True)
            self.assertEqual(HubStore(store.temp_dir).selected_count(), 3)
            self.assertEqual(restored.remove_ids([text.id]), 1)
            self.assertEqual(len(HubStore(store.temp_dir).items), 2)
            self.assertEqual(restored.clear(), 2)
            self.assertEqual(json.loads(state.read_text()), [])
            self.assertFalse(Path(image.path).exists())
            self.assertTrue(folder.is_dir())

    def test_invalid_state_does_not_stop_store_initialization(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / 'state.json'
            for content in ('{broken', '{"kind": "text"}'):
                with self.subTest(content=content):
                    state.write_text(content)
                    self.assertEqual(HubStore(td).items, [])

    def test_safe_zip_skips_symlinks_and_includes_regular_files(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src_dir = td_path / 'folder'
            src_dir.mkdir()
            reg = src_dir / 'hello.txt'
            reg.write_text('inside', encoding='utf-8')
            outside = td_path / 'secret.txt'
            outside.write_text('secret', encoding='utf-8')
            sym = src_dir / 'escape.txt'
            sym.symlink_to(outside)

            store = HubStore(td_path / 'temp')
            store.add_paths([str(src_dir)])
            store.add_text('quick memo')
            root_link = td_path / 'root-link'
            root_link.symlink_to(src_dir, target_is_directory=True)
            store.items.extend([
                HubItem('symlink-file', 'file', 'symlink', str(sym)),
                HubItem('symlink-dir', 'folder', 'symlink', f'{root_link}/'),
            ])
            out_zip = safe_zip_items(store.items, td_path / 'out')
            self.assertIsNotNone(out_zip)
            with zipfile.ZipFile(out_zip, 'r') as zf:
                names = zf.namelist()
            self.assertIn('folder/hello.txt', names)
            self.assertIn('note-1.txt', names)
            self.assertFalse(any('escape' in n or 'secret' in n for n in names))
            self.assertFalse(any(n.startswith('root-link/') for n in names))

    def test_window_geometry_edges(self):
        self.assertEqual(compute_window_geometry('right'), (108, 520, (88, 228, 20, 64)))
        self.assertEqual(compute_window_geometry('left'), (108, 520, (0, 228, 20, 64)))
        self.assertEqual(compute_window_geometry('top'), (560, 108, (244, 0, 72, 20)))
        self.assertEqual(compute_window_geometry('unknown'), compute_window_geometry('right'))

    def test_parse_uri_list_and_gnome_copied_files(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / '我的 文档.txt'
            f.write_text('ok', encoding='utf-8')
            raw_gnome = f"copy\nfile://{str(f).replace(' ', '%20')}\n"
            self.assertEqual(parse_uri_list(raw_gnome), [str(f)])
            self.assertEqual(parse_uri_list(f"# comment\r\n{str(f)}\r\n"), [str(f)])
            self.assertEqual(parse_uri_list("file://remotehost/etc/passwd\nfile:///tmp/bad%00file\nfile://[::1/bad"), [])
            self.assertEqual(parse_uri_list(f"cut\nfile://localhost{f.as_uri()[7:]}"), [str(f)])

    def test_decode_drop_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'image.png'
            py_file = Path(td) / 'demo.py'
            log_file = Path(td) / 'app.log'
            path.touch()
            py_file.write_text('print(1)\n', encoding='utf-8')
            log_file.write_text('info\n', encoding='utf-8')
            uri = path.as_uri().encode()
            py_uri = py_file.as_uri().encode()
            self.assertEqual(decode_drop_bytes('text/uri-list', uri), ('paths', [str(path)]))
            self.assertEqual(decode_drop_bytes('x-special/gnome-copied-files', b'cut\n' + uri),
                             ('paths', [str(path)]))
            self.assertEqual(decode_drop_bytes('application/vnd.code.uri-list', py_uri),
                             ('paths', [str(py_file)]))
            self.assertEqual(decode_drop_bytes('codefiles', f'["{py_file}", "{log_file}"]'.encode()),
                             ('paths', [str(py_file), str(log_file)]))
            self.assertEqual(decode_drop_bytes('ResourceURLs', f'["{py_file.as_uri()}"]'.encode()),
                             ('paths', [str(py_file)]))
            moz_payload = f'{log_file.as_uri()}\n/tmp\n'.encode('utf-16-le')
            self.assertEqual(decode_drop_bytes('text/x-moz-url', moz_payload),
                             ('paths', [str(log_file)]))
            self.assertEqual(decode_drop_bytes('text/x-moz-url', b'https://example.com\n/tmp\n'),
                             ('empty', ''))
            self.assertEqual(decode_drop_bytes('resourceurls', f'["{py_file.as_uri()}"]'.encode()),
                             ('paths', [str(py_file)]))
            self.assertEqual(decode_drop_bytes('codefiles', f'["{py_file}\\n{log_file}"]'.encode()),
                             ('empty', ''))
            self.assertEqual(decode_drop_bytes('STRING', 'café'.encode('latin-1')), ('text', 'café'))
            self.assertEqual(decode_drop_bytes('text/plain;charset=utf-8', uri), ('paths', [str(path)]))
            self.assertEqual(decode_drop_bytes('UTF8_STRING', f"'{py_file}'".encode()),
                             ('paths', [str(py_file)]))
            self.assertEqual(decode_drop_bytes('text/plain', b' \x00hi\xff\n'), ('text', 'hi\ufffd'))
            self.assertEqual(decode_drop_bytes('text/uri-list', b'file://remote/file'), ('empty', ''))
            self.assertEqual(decode_drop_bytes('text/plain', b'x' * (TEXT_MAX_BYTES + 1)), ('empty', ''))
            self.assertEqual(decode_drop_bytes('image/png', VALID_PNG), ('image', VALID_PNG))
            self.assertEqual(decode_drop_bytes('image/png', b'not-an-image'), ('empty', ''))
            self.assertEqual(decode_drop_bytes('image/png', b''), ('empty', ''))
            self.assertEqual(decode_drop_bytes('application/octet-stream', b'unknown'), ('empty', ''))

    def test_build_drag_payloads(self):
        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / '我的 图.png'
            image.touch()
            folder = Path(td) / 'folder'
            folder.mkdir()
            items = [
                HubItem('note', 'text', '', text='first'),
                HubItem('image', 'image', '', str(image)),
                HubItem('missing', 'file', '', str(image) + '.missing'),
                HubItem('nul', 'file', '', str(image) + '\x00'),
                HubItem('note2', 'text', '', text='second'),
            ]
            uri = image.as_uri()
            self.assertEqual(build_drag_payloads(items), {
                'item_ids': ['note', 'image', 'note2'],
                'file_paths': [str(image)],
                'uris': [uri],
                'uri_list_bytes': f'{uri}\r\n'.encode(),
                'gnome_copied_bytes': f'copy\n{uri}'.encode(),
                'text': 'first\nsecond',
                'thumb_path': str(image),
            })
            items.append(HubItem('folder', 'folder', '', str(folder)))
            self.assertEqual(build_drag_payloads(items)['thumb_path'], '')
            self.assertEqual(build_drag_payloads(items)['uris'], [uri, folder.as_uri()])
            self.assertEqual(build_drag_payloads([])['uri_list_bytes'], b'')


class _ControllerHost:
    """Attach real GTK controllers without requiring a display for a widget."""

    def add_controller(self, controller):
        self.controller = controller

    def get_display(self):
        return None


class _TestDrop:
    def __init__(self, offers, values=None, actions=Gdk.DragAction.COPY):
        self.offers = offers
        self.values = values or {}
        self.actions = actions
        self.reads = []
        self.finished = []
        self.streams = []

    def get_actions(self):
        return self.actions

    def get_formats(self):
        return Gdk.ContentFormats.new(list(self.offers))

    def read_async(self, mimes, _priority, _cancellable, callback, limit):
        mime, = mimes
        self.reads.append(mime)
        GLib.idle_add(callback, self, mime, limit)

    def read_finish(self, mime):
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(self.offers[mime]))
        self.streams.append(stream)
        return stream, mime

    def read_value_async(self, gtype, _priority, _cancellable, callback):
        self.reads.append(gtype)
        GLib.idle_add(callback, self, gtype)

    def read_value_finish(self, gtype):
        return self.values.get(gtype)

    def finish(self, action):
        self.finished.append(action)


class DropHubDndTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.items = []
        self.dragging_out = False

        def accept(kind, value):
            self.events.append((kind, value))
            return 1

        self.controller = DropHubDndController(
            lambda: self.dragging_out,
            lambda active: self.events.append(('hover', active)),
            lambda paths: accept('paths', paths),
            lambda data: accept('image', data),
            lambda text: accept('text', text),
            lambda anchor: self.items if anchor == 'anchor' else [],
            lambda active, ids, cancelled: self.events.append((active, ids, cancelled)),
        )
        self.host = _ControllerHost()
        self.target = self.controller.attach_drop_target(self.host)

    def complete_drop(self, drop):
        self.assertTrue(self.controller._drop(self.target, drop, 0, 0))
        self.assertEqual(drop.finished, [])
        loop = GLib.MainLoop()
        timer = GLib.timeout_add(2000, lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1])

        def complete():
            if not drop.finished or any(not stream.is_closed() for stream in drop.streams):
                return GLib.SOURCE_CONTINUE
            loop.quit()
            return GLib.SOURCE_REMOVE

        poll = GLib.timeout_add(1, complete)
        loop.run()
        context = loop.get_context()
        for source_id in (poll, timer):
            source = context.find_source_by_id(source_id)
            if source is not None:
                source.destroy()
        self.assertEqual(len(drop.finished), 1)
        self.assertTrue(all(stream.is_closed() for stream in drop.streams))

    def test_target_formats_and_actions(self):
        self.assertIsInstance(self.target, Gtk.DropTargetAsync)
        self.assertIs(self.host.controller, self.target)
        self.assertEqual(self.target.get_propagation_phase(), Gtk.PropagationPhase.CAPTURE)
        self.assertEqual(self.target.get_actions(), Gdk.DragAction.COPY | Gdk.DragAction.LINK)
        formats = self.target.get_formats()
        self.assertTrue(all(formats.contain_mime_type(mime) for mime in DROP_MIMES))
        self.assertTrue(all(formats.contain_gtype(gtype) for gtype in DROP_TYPES))
        uri = {'text/uri-list': b'file:///example'}
        self.assertFalse(self.controller._accept(self.target, _TestDrop(uri, actions=Gdk.DragAction.MOVE)))
        self.assertFalse(self.controller._accept(self.target, _TestDrop({'unknown/type': b''})))
        self.assertTrue(self.controller._accept(self.target, _TestDrop({'application/vnd.portal.filetransfer': b'portal'})))
        self.assertTrue(self.controller._accept(self.target, _TestDrop({'image/png': VALID_PNG})))
        self.assertTrue(self.controller._accept(self.target, _TestDrop(uri)))
        self.dragging_out = True
        self.assertFalse(self.controller._accept(self.target, _TestDrop(uri)))

    def test_uri_stream_precedes_portal_and_finishes_with_copy(self):
        drop = _TestDrop({
            'application/vnd.portal.filetransfer': b'portal',
            'x-special/gnome-copied-files': b'copy\nfile:///fallback',
            'text/uri-list': b'#' + b'x' * 65536 + b'\r\nfile:///preferred',
        }, actions=Gdk.DragAction.COPY | Gdk.DragAction.LINK)
        self.assertEqual(self.controller._drag_enter(self.target, drop, 0, 0), Gdk.DragAction.COPY)
        self.complete_drop(drop)
        self.assertEqual(drop.reads, ['text/uri-list'])
        self.assertEqual(drop.finished, [Gdk.DragAction.COPY])
        self.assertEqual(self.events, [('hover', True), ('paths', ['/preferred']), ('hover', False)])

    def test_fallback_uses_gnome_mime_before_portal_and_supports_link(self):
        drop = _TestDrop({
            'text/uri-list': b'file://remote/path',
            'x-special/gnome-copied-files': b'copy\nfile:///fallback',
            'application/vnd.portal.files': b'portal',
        }, actions=Gdk.DragAction.LINK)
        self.complete_drop(drop)
        self.assertEqual(drop.reads, ['text/uri-list', 'x-special/gnome-copied-files'])
        self.assertEqual(drop.finished, [Gdk.DragAction.LINK])
        self.assertEqual(self.events, [('paths', ['/fallback']), ('hover', False)])

    def test_portal_value_fallback_and_total_failure(self):
        file = Gio.File.new_for_path('/local')
        drop = _TestDrop({'application/vnd.portal.filetransfer': b'portal'}, {Gio.File.__gtype__: file})
        self.complete_drop(drop)
        self.assertEqual(drop.reads, [Gdk.FileList.__gtype__, Gio.File.__gtype__])
        self.assertEqual(drop.finished, [Gdk.DragAction.COPY])
        self.assertEqual(self.events, [('paths', ['/local']), ('hover', False)])

        oversized = _TestDrop({'text/plain': b'x' * (TEXT_MAX_BYTES + 1)})
        self.complete_drop(oversized)
        self.assertEqual(oversized.finished, [Gdk.DragAction(0)])
        self.assertEqual(self.events[-1], ('hover', False))

    def test_image_mime_precedes_text_and_failed_reads_fall_through(self):
        drop = _TestDrop({'image/jpeg': VALID_JPEG, 'text/plain': b'note'})
        self.complete_drop(drop)
        self.assertEqual(drop.reads, ['image/jpeg'])
        self.assertEqual(self.events, [('image', VALID_JPEG), ('hover', False)])

        self.events.clear()
        drop = _TestDrop({'image/png': b'1' * (IMAGE_MAX_BYTES + 1), 'text/plain': b'note'})
        self.complete_drop(drop)
        self.assertEqual(drop.reads, ['image/png', 'text/plain'])
        self.assertEqual(self.events, [('text', 'note'), ('hover', False)])

        self.events.clear()
        drop = _TestDrop({
            'text/uri-list': b'file://remote/path',
            'text/plain;charset=utf-8': b' \0 ',
            'text/plain': b'note',
        })
        self.complete_drop(drop)
        self.assertEqual(drop.reads, ['text/uri-list', 'text/plain;charset=utf-8', 'text/plain'])
        self.assertEqual(self.events, [('text', 'note'), ('hover', False)])

    def test_drag_source_providers_and_cancel_lifecycle(self):
        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / 'file'
            file.touch()
            self.items = [HubItem('f', 'file', '', str(file)), HubItem('n', 'text', '', text='note')]
            source = self.controller.attach_drag_source(self.host, 'anchor')
            self.assertEqual(source.get_actions(), Gdk.DragAction.COPY)
            provider = source.emit('prepare', 0.0, 0.0)
            formats = provider.ref_formats()
            self.assertTrue(formats.contain_gtype(Gdk.FileList.__gtype__))
            self.assertTrue(formats.contain_gtype(str))
            self.assertTrue(formats.contain_mime_type('text/uri-list'))
            self.assertTrue(formats.contain_mime_type('x-special/gnome-copied-files'))
            source.emit('drag-begin', None)
            source.emit('drag-cancel', None, Gdk.DragCancelReason.NO_TARGET)
            source.emit('drag-end', None, False)
            self.assertEqual(self.events, [(True, ['f', 'n'], False), (False, ['f', 'n'], True)])
            self.items = [self.items[1]]
            self.assertTrue(source.emit('prepare', 0.0, 0.0).ref_formats().contain_gtype(str))
            source.emit('drag-begin', None)
            source.emit('drag-end', None, True)
            self.assertEqual(self.events[-2:], [(True, ['n'], False), (False, ['n'], False)])
            self.items = []
            self.assertIsNone(source.emit('prepare', 0.0, 0.0))


class HubGridTests(unittest.TestCase):
    def test_tile_selection_and_menu(self):
        import drop_hub
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            store = HubStore(Path(td) / 'temp')
            app = Gtk.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)
            app.register(None)
            with patch.object(drop_hub, 'HubStore', return_value=store), patch.object(drop_hub, '_load_settings', return_value=None):
                window = drop_hub.DropHubWindow(app, 'top')
            try:
                self.assertFalse(window._controls.get_visible())
                self.assertFalse(hasattr(window, '_tools'))
                self.assertFalse(hasattr(window, '_handle_grip'))
                self.assertIs(window._handle_inner.get_first_child(), window._handle_ico)
                self.assertIsNone(window._handle_ico.get_next_sibling())
                self.assertFalse(hasattr(window, '_batch_drag_pill'))
                self.assertIs(window._drawer.get_first_child(), window._scroll)
                self.assertTrue(window._drawer.has_css_class('hub-drawer'))
                provider = Gtk.CssProvider()
                errors = []
                provider.connect('parsing-error', lambda _p, _s, error: errors.append(error.message))
                provider.load_from_string(drop_hub.HUB_CSS)
                self.assertEqual(errors, [])
                self.assertEqual(window._grid.get_orientation(), Gtk.Orientation.HORIZONTAL)
                for name in ['爱在西元前.mp3', '硕士学位论文最终修改版本.docx']:
                    path = Path(td) / name
                    path.touch()
                    window._on_drop_paths([str(path)])
                item, tile = window._rows[0]
                button = tile.get_child()
                content = button.get_child()
                icon, label = content.get_first_child(), content.get_last_child()
                self.assertEqual(label.get_label(), short_hub_title(item.title))
                self.assertEqual(button.get_tooltip_text(), item.title)
                self.assertEqual(icon.get_tooltip_text(), item.title)
                self.assertEqual(label.get_tooltip_text(), item.title)
                self.assertIs(icon.get_next_sibling(), label)
                self.assertIsNone(label.get_next_sibling())
                self.assertIsNone(button.get_next_sibling())
                pop = window._item_menu(button, item)
                window._item_popovers[item.id] = pop
                self.assertIs(pop.get_parent(), button)
                global_labels = []
                child = window._actions.get_child().get_first_child()
                while child is not None:
                    if isinstance(child, Gtk.Button):
                        global_labels.append(child.get_label())
                    child = child.get_next_sibling()
                self.assertIn('添加文件', global_labels)
                self.assertIn('保持展开 · 连续收集', global_labels)
                self.assertIn('全选当前列表', global_labels)
                self.assertIn('收起中转站', global_labels)
                with patch.object(window, '_open_path') as launch:
                    button.emit('clicked')
                    self.assertTrue(item.selected)
                    self.assertTrue(tile.has_css_class('selected'))
                    launch.assert_not_called()
                    button.emit('clicked')
                    self.assertFalse(item.selected)
                    window._on_toggle_select_all()
                    self.assertEqual(len(window._drag_items(item.id)), 2)
                    # The menu was created before the selection changed.
                    flow = pop.get_child().get_first_child()
                    while flow and not (isinstance(flow, Gtk.Button) and flow.get_label().startswith('流转')):
                        flow = flow.get_next_sibling()
                    self.assertIsNotNone(flow)
                    with patch.object(window, '_open_flow_window') as send:
                        flow.emit('clicked')
                        self.assertEqual(len(send.call_args.args[0]), 2)
                        button.emit('clicked')
                        flow.emit('clicked')
                        self.assertEqual(send.call_args.args[0], [item])
                    window._settings = Gio.Settings.new_full(
                        drop_hub._load_settings().props.settings_schema, Gio.memory_settings_backend_new(), None)
                    window._settings.set_boolean('reduce-motion', True)
                    window._drawer_motion(True)
                    self.assertEqual(window._reveal.get_transition_duration(), 0)
                    window._settings = None
                window._apply_edge_layout('right')
                self.assertEqual(window._grid.get_orientation(), Gtk.Orientation.VERTICAL)
                window._show_search(True)
                window._search.set_text('西元前')
                self.assertEqual(len(window._visible_ids()), 1)
                self.assertFalse(hasattr(window, '_batch_drag_pill'))
                window._apply_edge_layout('left')
                self.assertEqual(window._grid.get_orientation(), Gtk.Orientation.VERTICAL)
                window._rebuild_list()
                self.assertEqual(window._item_popovers, {})
            finally:
                window.cleanup()
                window.destroy()


if __name__ == '__main__':
    unittest.main()
