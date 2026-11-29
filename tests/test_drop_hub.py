import os
import tempfile
import unittest
import zipfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'app'))

from drop_hub_logic import HubStore, compute_window_geometry, parse_uri_list, safe_zip_items


class DropHubLogicTests(unittest.TestCase):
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

            temp_item = store.add_temp_image_bytes(b'\x89PNG\r\n\x1a\n1234', 'clip')
            self.assertIsNotNone(temp_item)
            self.assertTrue(Path(temp_item.path).is_file())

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
            out_zip = safe_zip_items(store.items, td_path / 'out')
            self.assertIsNotNone(out_zip)
            with zipfile.ZipFile(out_zip, 'r') as zf:
                names = zf.namelist()
            self.assertIn('folder/hello.txt', names)
            self.assertIn('note-1.txt', names)
            self.assertFalse(any('escape' in n or 'secret' in n for n in names))

    def test_window_geometry_edges(self):
        rw, rh, (rx, ry, rhw, rhh) = compute_window_geometry('right')
        self.assertEqual((rw, rh), (316, 440))
        self.assertEqual(rx + rhw, rw)
        lw, lh, (lx, ly, lhw, lhh) = compute_window_geometry('left')
        self.assertEqual(lx, 0)
        tw, th, (tx, ty, thw, thh) = compute_window_geometry('top')
        self.assertEqual((tw, th), (440, 292))
        self.assertEqual(ty, 0)
        self.assertEqual(tx + thw // 2, tw // 2)

    def test_parse_uri_list_and_gnome_copied_files(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / '我的 文档.txt'
            f.write_text('ok', encoding='utf-8')
            raw_gnome = f"copy\nfile://{str(f).replace(' ', '%20')}\n"
            self.assertEqual(parse_uri_list(raw_gnome), [str(f)])
            self.assertEqual(parse_uri_list(f"# comment\r\n{str(f)}\r\n"), [str(f)])
            self.assertEqual(parse_uri_list("file://remotehost/etc/passwd\nfile:///tmp/bad%00file\nfile://[::1/bad"), [])


if __name__ == '__main__':
    unittest.main()
