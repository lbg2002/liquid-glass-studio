import os,sys,unittest
from pathlib import Path
os.environ["GSETTINGS_BACKEND"]="memory"
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"app"),str(ROOT/"sdk")]
import gi
gi.require_version("Gtk","4.0")
gi.require_version("Adw","1")
from gi.repository import Adw,Gtk
from settings_bridge import SettingsBridge
from integration_center import IntegrationCenter,decode_status,read_prefs,KEYS,find_desktop_app
from main import NAV_GROUPS,PAGE_NAMES,PAGE_LABELS
from browser_setup import browser_origin,diagnostic_label

class CenterTests(unittest.TestCase):
    def test_parsers(self):
        self.assertIsNone(find_desktop_app(('liquid-bridge-absent-test-ecf123.desktop',)))
        self.assertIsNone(decode_status('{"protocol":1,"enabled":true,"sessions":999}'))
        self.assertIsNone(decode_status('{"protocol":true,"enabled":true,"sessions":0,"challenges":0,"active":0}'))
        self.assertEqual(decode_status('{"protocol":1,"enabled":false,"sessions":0,"challenges":0,"active":0,"secret":"x"}')["active"],0)
        self.assertEqual(decode_status('{"protocol":1,"enabled":false,"sessions":0,"challenges":0,"active":0,"reason":"helper-unavailable"}')["reason"],"helper-unavailable")
        self.assertIsNone(read_prefs('{"v":1,"apps":{"browser.chrome":{"secret":"x"}}}'))
        self.assertEqual(read_prefs("{}"),{"v":1,"apps":{}})
        self.assertEqual(browser_origin("a"*32),"chrome-extension://"+"a"*32+"/")
        with self.assertRaises(ValueError):browser_origin("https://example.invalid")
        self.assertIn("连接未确认",diagnostic_label({"component":"verified","authorization":{"authorized":1,"match":0,"pending":0,"expired":0,"invalid":0}}))
        self.assertIn("授权状态未知",diagnostic_label({"component":"unverified","authorization":None}))
    def test_page(self):
        groups={name: tuple((page, label) for page, label, _ in items)
                for name, items in NAV_GROUPS}
        self.assertEqual(groups["文件与跨设备"], (
            ("hub","中转站与流转"), ("integrations","应用联动"), ("agents","智能体")))
        self.assertEqual(groups["性能与系统"], (
            ("power","性能与维护"), ("about","软件更新")))
        self.assertEqual(tuple(zip(PAGE_NAMES,PAGE_LABELS)),
                         tuple(item for group in groups.values() for item in group))
        self.assertEqual(len(PAGE_NAMES),len(set(PAGE_NAMES)))
        settings=SettingsBridge().settings
        for key in KEYS:settings.reset(key)
        center=IntegrationCenter(settings)
        self.assertFalse(center.master.get_active())
        self.assertFalse(center._setups["browser.chrome"].menu.get_sensitive())
        center.master.set_active(True)
        self.assertTrue(settings.get_boolean(KEYS[0]))
        row,toggle,cap,*_=center._apps["browser.chrome"]
        toggle.set_active(True)
        self.assertEqual(list(settings.get_strv(KEYS[1])),["browser.chrome"])
        self.assertNotIn("已连接",row.get_subtitle())
        self.assertFalse(center._visibility["browser.chrome"].get_active())
        center._visibility["browser.chrome"].set_active(True)
        self.assertTrue(read_prefs(settings.get_string(KEYS[3]))["apps"]["browser.chrome"]["visible"])
        cap.set_selected(3)
        self.assertEqual(read_prefs(settings.get_string(KEYS[3]))["apps"]["browser.chrome"]["power"],"eco")
        center.search.set_text("Chromium")
        center._filter()
        self.assertFalse(row.get_visible())
        center.set_active(True)
        self.assertTrue(center._watch)
        self.assertTrue(center._setups["browser.chrome"].menu.get_sensitive())
        setup=center._setups["browser.chrome"]
        epoch=setup._view_epoch
        center.set_active(False)
        center.set_active(True)
        setup._show_code=lambda *_:self.fail("stale code displayed")
        setup._done("pair",True,{"code":"a"*32},epoch)
        center.set_active(False)
        self.assertFalse(center._setups["browser.chrome"].menu.get_sensitive())
        self.assertEqual(center._watch,0)
        self.assertEqual(center._change,0)
        self.assertIsNone(center._cancel)
        center.set_active(False)
        center.master.set_active(False)
        self.assertFalse(settings.get_boolean(KEYS[0]))

if __name__=="__main__":
    Gtk.init()
    Adw.init()
    unittest.main()
