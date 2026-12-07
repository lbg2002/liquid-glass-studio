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
            self.assertEqual(page.row.get_subtitle(),'3.0.0')
            self.assertTrue(page.apply_button.get_sensitive())
            self.assertFalse(page.rollback_button.get_sensitive())
            dummy.status=lambda:{'state':{'phase':'applied'}}
            page.refresh_state()
            self.assertFalse(page.apply_button.get_sensitive())
            self.assertTrue(page.rollback_button.get_sensitive())
    def test_folder_row_and_path(self):
        self.assertEqual(containing_directory('/tmp/中文 空格.md'),'/tmp')
        self.assertEqual(containing_directory('/foo'),'/')
        self.assertIsNone(containing_directory('relative'))
        self.assertIsNone(containing_directory('/tmp/a\0b'))
        calls=[]
        dummy=SimpleNamespace(_make_item_thumb=lambda _:Gtk.Image(),
            _on_item_toggled=lambda *_:None,_open_path=lambda p:calls.append(('open',p)),
            _reveal_path=lambda p:calls.append(('folder',p)),_on_remove_item=lambda p:calls.append(('remove',p)),
            _dnd=SimpleNamespace(attach_drag_source=lambda *_,**__:None))
        item=HubItem('id','file','README.md','/tmp/README.md')
        row=DropHubWindow._make_item_row(dummy,item)
        children=[];child=row.get_first_child()
        while child is not None:
            if isinstance(child,Gtk.Button):children.append(child)
            child=child.get_next_sibling()
        self.assertEqual([b.get_tooltip_text() for b in children],['打开','打开所在文件夹','移出中转站'])
        children[1].emit('clicked')
        self.assertEqual(calls,[('folder','/tmp/README.md')])
        text=DropHubWindow._make_item_row(dummy,HubItem('text','text','Note',text='hi'))
        child=text.get_first_child();buttons=[]
        while child is not None:
            if isinstance(child,Gtk.Button):buttons.append(child.get_tooltip_text())
            child=child.get_next_sibling()
        self.assertEqual(buttons,['移出中转站'])
    def test_reveal_fallback(self):
        errors=[];reveal_file('relative',errors.append)
        self.assertEqual(errors,['无效的文件路径'])
if __name__=='__main__':
    Gtk.init();Adw.init();unittest.main()
