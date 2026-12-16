import os
import sys
import json
import tempfile
import unittest
import subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island.browser_components import BrowserComponents,NAME
from liquid_island.policy import PolicyError

ORIGIN="chrome-extension://"+"a"*32+"/"

class ComponentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config=Path(self.tmp.name)/"config"
        self.c=BrowserComponents(self.config,ROOT)
    def install(self,adapter="browser.chrome"):
        return self.c.install(adapter,ORIGIN,confirmed=True,native_verified=True)
    def test_preview_install_pair_remove(self):
        p=self.c.preview("browser.chrome",ORIGIN)
        self.assertFalse(self.config.exists())
        self.assertEqual(p["manifestData"]["allowed_origins"],[ORIGIN])
        with self.assertRaises(PolicyError):self.c.install("browser.chrome",ORIGIN,confirmed=True)
        self.assertFalse(self.config.exists())
        p=self.install()
        host=Path(p["host"]);manifest=Path(p["manifest"])
        self.assertEqual(host.stat().st_mode&0o777,0o700)
        self.assertEqual(manifest.stat().st_mode&0o777,0o600)
        self.assertEqual(self.c.verify("browser.chrome"),ORIGIN)
        self.assertFalse((self.config/"liquid-shell/bridge-grants").exists())
        with self.assertRaises(PolicyError):self.install()
        env=dict(os.environ,XDG_CONFIG_HOME=str(self.config))
        result=subprocess.run([str(host),"https://example.invalid/"],env=env,capture_output=True,timeout=5)
        self.assertEqual(result.returncode,1);self.assertEqual(result.stdout,b"")
        code=self.c.begin_pairing("browser.chrome",confirmed=True)["code"]
        token=self.c.pairing.redeem("browser.chrome",ORIGIN,code)["token"]
        self.c.pairing.authorize("browser.chrome",ORIGIN,token)
        self.assertTrue(self.c.remove("browser.chrome",confirmed=True))
        self.assertFalse(host.exists());self.assertFalse(manifest.exists())
        with self.assertRaises(PolicyError):self.c.pairing.authorize("browser.chrome",ORIGIN,token)
    def test_safe_repair(self):
        p=self.install()
        managed,manifest=self.c.paths("browser.chrome")
        ledger=managed/"owned.json"
        code=self.c.begin_pairing("browser.chrome",confirmed=True)["code"]
        token=self.c.pairing.redeem("browser.chrome",ORIGIN,code)["token"]
        self.assertEqual(self.c.repair("browser.chrome",confirmed=True),{"changed":False,"requiresPairing":False})
        self.c.pairing.authorize("browser.chrome",ORIGIN,token)
        data=json.loads(ledger.read_text())
        data["sourceHash"]="0"*64
        ledger.write_text(json.dumps(data))
        with self.assertRaises(PolicyError):self.c.verify("browser.chrome")
        with self.assertRaises(PolicyError):self.c.repair("browser.chrome")
        before=manifest.read_bytes()
        self.assertEqual(self.c.repair("browser.chrome",confirmed=True),{"changed":True,"requiresPairing":True})
        self.assertEqual(self.c.verify("browser.chrome"),ORIGIN)
        self.assertEqual(manifest.read_bytes(),before)
        with self.assertRaises(PolicyError):self.c.pairing.authorize("browser.chrome",ORIGIN,token)
        manifest.write_text("foreign")
        with self.assertRaises(PolicyError):self.c.repair("browser.chrome",confirmed=True)
        self.assertEqual(manifest.read_text(),"foreign")
    def test_foreign_and_changed_file(self):
        managed,manifest=self.c.paths("browser.chrome")
        manifest.parent.mkdir(parents=True)
        manifest.write_text("foreign")
        with self.assertRaises(PolicyError):self.install()
        self.assertEqual(manifest.read_text(),"foreign")
        manifest.unlink()
        p=self.install()
        manifest.write_text("modified")
        with self.assertRaises(PolicyError):self.c.verify("browser.chrome")
        with self.assertRaises(PolicyError):self.c.remove("browser.chrome",confirmed=True)
        self.assertEqual(manifest.read_text(),"modified")
        self.assertTrue(Path(p["host"]).exists())
    def test_symlink_and_channel_separation(self):
        self.config.mkdir()
        target=Path(self.tmp.name)/"other";target.mkdir()
        (self.config/"google-chrome").symlink_to(target)
        with self.assertRaises(PolicyError):self.install()
        self.assertEqual(list(target.iterdir()),[])
        p=self.install("browser.chromium")
        self.assertIn("/chromium/NativeMessagingHosts/",p["manifest"])
        self.assertTrue(self.c.remove("browser.chromium",confirmed=True))
if __name__=="__main__":unittest.main()
