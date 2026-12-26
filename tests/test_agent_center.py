import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'app'),str(ROOT/'sdk')]
import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
from gi.repository import Gtk,Adw
from agent_center import AgentCenter
from liquid_island.policy import GrantStore
from liquid_island.monitor import AgentMonitor,MAX_EVENTS
from drop_hub_reveal import containing_directory,reveal_file
from drop_hub import DropHubWindow
from drop_hub_logic import HubItem
from types import SimpleNamespace

class CenterTest(unittest.TestCase):
    def test_monitor_and_ui(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=GrantStore(Path(tmp)/'grants')
            monitor=AgentMonitor(store)
            store.grant('qa',['display'])
            data=store.authorize('qa')
            with monitor.session('qa',data['generation']):
                self.assertTrue(monitor.sessions()[0]['authorized'])
                monitor.record('qa','notify','ok')
                center=AgentCenter(lambda _:None,store)
                center.refresh()
                self.assertIn('1 个运行',center.summary.get_subtitle())
                self.assertEqual(center._grant_rows[0].get_title(),'qa')
                center.edit_grant(store.list()[0])
                self.assertTrue(center.scope_checks['display'].get_active())
                center.scope_checks['interact'].set_active(True)
                center.apply()
                self.assertIn('interact',store.list()[0]['scopes'])
                self.assertFalse(monitor.sessions()[0]['authorized'])
                center.revoke('qa')
                self.assertFalse(store.list())
            self.assertFalse(monitor.sessions())
            self.assertTrue(all(set(e)=={'profile','operation','outcome','at'} for e in monitor.events()))
            for i in range(MAX_EVENTS+5):monitor.record('qa','notify','ok' if i%2 else 'failed')
            self.assertEqual(len(monitor.events()),MAX_EVENTS)
            center.clear_history()
            self.assertEqual(monitor.events(),[])
    def test_maintenance_page(self):
        from maintenance_page import MaintenancePage
        from types import SimpleNamespace
        dummy=SimpleNamespace(current_version=lambda:'3.0.0',status=lambda:{'state':{'phase':'staged'}},last_result=lambda:None)
        with patch('maintenance_page.Maintenance',return_value=dummy):
            page=MaintenancePage(lambda _:None)
            self.assertEqual(page.button.get_label(), '检查更新')
            self.assertFalse(hasattr(page, 'rollback_button'))
            self.assertFalse(hasattr(page, 'stage'))
            win = Gtk.Window()
            win.set_child(page)
            win.present()
            try:
                page._checked(None, None)
                self.assertEqual(page.title.get_text(), '已是最新版本')
                offer = dict(tag='v3.1.0', size=1048576, notes='•  新功能 <test>', token='test')
                with patch.object(page, '_start') as start:
                    page._checked(offer, None)
                    if page.dialog is None:
                        page._confirm()
                    page.dialog.emit('response', 'cancel')
                    start.assert_not_called()
                    page._checked(offer, None)
                    if page.dialog is None:
                        page._confirm()
                    page.dialog.emit('response', 'install')
                    start.assert_called_once_with(offer)
                page._event('download', .63)
                self.assertEqual(page.progress.get_fraction(), .63)
                page._event('verify', None)
                self.assertTrue(page.busy)
                page._event('error', '未能下载')
                self.assertFalse(page.busy)
                self.assertEqual(page.button.get_label(), '重试')
            finally:
                win.destroy()
    def test_folder_menu_and_path(self):
        self.assertEqual(containing_directory('/tmp/中文 空格.md'), '/tmp')
        self.assertEqual(containing_directory('/foo'), '/')
        self.assertIsNone(containing_directory('relative'))
        self.assertIsNone(containing_directory('/tmp/a\0b'))
        revealed = []
        handed_off = []

        def make_menu(item, selected=()):
            popover = Gtk.Popover()
            box = Gtk.Box()
            popover.set_child(box)
            window = SimpleNamespace(
                _make_menu=lambda _: (popover, box),
                _action=DropHubWindow._action,
                _reveal_path=revealed.append,
                _drag_items=lambda _: selected,
                _open_flow_window=lambda items: handed_off.append([entry.path for entry in items]),
            )
            window._resolve_flow_items = lambda entry: DropHubWindow._resolve_flow_items(window, entry)
            DropHubWindow._item_menu(window, Gtk.MenuButton(), item)
            buttons = {}
            child = box.get_first_child()
            while child is not None:
                if isinstance(child, Gtk.Button):
                    buttons[child.get_label()] = child
                child = child.get_next_sibling()
            return popover, buttons

        with tempfile.TemporaryDirectory() as tmp:
            readme = Path(tmp) / 'README.md'
            second = Path(tmp) / '第二 文件.md'
            readme.touch()
            second.touch()
            item = HubItem('readme', 'file', readme.name, str(readme))
            other = HubItem('other', 'file', second.name, str(second), selected=True)

            popover, buttons = make_menu(item)
            self.assertEqual(list(buttons), [
                '预览', '流转到设备…', '打开', '打开所在文件夹', '复制路径', '固定', '移出中转站'])
            buttons['打开所在文件夹'].emit('clicked')
            self.assertEqual(revealed, [str(readme)])
            buttons['流转到设备…'].emit('clicked')
            self.assertEqual(handed_off, [[str(readme)]])

            item.selected = True
            missing = HubItem('gone', 'file', 'gone.md', str(Path(tmp) / 'gone.md'), selected=True)
            text = HubItem('text', 'text', 'Note', text='hi', selected=True)
            popover, buttons = make_menu(item, [item, missing, text, other])
            buttons['流转已选 2 项到设备…'].emit('clicked')
            self.assertEqual(handed_off[-1], [str(readme), str(second)])

            popover, buttons = make_menu(text)
            self.assertEqual(list(buttons), ['预览', '固定', '移出中转站'])
    def test_reveal_fallback(self):
        errors=[];reveal_file('relative',errors.append)
        self.assertEqual(errors,['无效的文件路径'])
if __name__=='__main__':
    Gtk.init();Adw.init();unittest.main()
