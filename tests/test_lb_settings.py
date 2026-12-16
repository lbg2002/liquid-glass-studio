import os,sys,json,tempfile,unittest
from pathlib import Path
os.environ["GSETTINGS_BACKEND"]="memory"
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/"app"),str(root/"sdk")]
from settings_bridge import SettingsBridge
from liquid_island.bridge_policy import BridgeGrantStore
from liquid_island.policy import PolicyError,SCOPES
from liquid_island.client import CONFIG_KEYS

class BridgeSettings(unittest.TestCase):
    def test_config_isolation(self):
        b=SettingsBridge();b.reset_defaults();s=b.settings
        self.assertFalse(s.get_boolean("island-bridge-enabled"))
        self.assertTrue(b.import_config_json(json.dumps({"island-enabled":False,"island-bridge-enabled":True,"island-bridge-prefs":"bad"})))
        self.assertFalse(s.get_boolean("island-enabled"))
        self.assertFalse(s.get_boolean("island-bridge-enabled"))
        self.assertNotIn("island-bridge-prefs",json.loads(b.export_config_json()))
        with self.assertRaises(ValueError):b.set_value("island-bridge-enabled",True)
        s.set_boolean("island-bridge-enabled",True);b.reset_defaults()
        self.assertFalse(s.get_boolean("island-bridge-enabled"))
        self.assertNotIn("downloads.read",SCOPES)
        self.assertNotIn("island-bridge-enabled",CONFIG_KEYS)
    def test_grant(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"v1";store=BridgeGrantStore(root,clock=lambda:100)
            with self.assertRaises(PolicyError):store.issue_local("browser.chrome",["downloads.read"])
            self.assertFalse(root.exists())
            with self.assertRaises(PolicyError):store.issue_local("browser.chrome",["downloads.control"],confirmed=True)
            a=store.issue_local("browser.chrome",["downloads.read"],confirmed=True);p=a["profileRef"]
            self.assertNotIn("key",a)
            path=root/(p+".json")
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            self.assertEqual(root.stat().st_mode&0o777,0o700)
            self.assertEqual(len(store.authorize(p,"browser.chrome",a["generation"],"downloads.read")["key"]),64)
            with self.assertRaises(PolicyError):store.authorize(p,"browser.chromium",a["generation"],"downloads.read")
            b=store.issue_local("browser.chrome",["downloads.read"],confirmed=True,p=p)
            with self.assertRaises(PolicyError):store.authorize(p,"browser.chrome",a["generation"],"downloads.read")
            with self.assertRaises(PolicyError):BridgeGrantStore(root,clock=lambda:999999).authorize(p,"browser.chrome",b["generation"],"downloads.read")
            path.chmod(0o644)
            with self.assertRaises(PolicyError):store.authorize(p,"browser.chrome",b["generation"],"downloads.read")
            path.chmod(0o600);path.write_text('{"v":1,"v":1}')
            with self.assertRaises(PolicyError):store.authorize(p,"browser.chrome",b["generation"],"downloads.read")
            path.unlink();path.symlink_to("/etc/passwd")
            with self.assertRaises(PolicyError):store.authorize(p,"browser.chrome",b["generation"],"downloads.read")
            self.assertTrue(store.revoke_local(p))
            with self.assertRaises(PolicyError):store.authorize(p,"browser.chrome",b["generation"],"downloads.read")
            alias=Path(d)/"alias";alias.symlink_to(root)
            with self.assertRaises(PolicyError):BridgeGrantStore(alias).issue_local("manager",["bridge.inspect"],confirmed=True)
if __name__=="__main__":unittest.main()
