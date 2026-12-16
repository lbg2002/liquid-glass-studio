import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island.bridge_policy import BridgeGrantStore
from liquid_island.policy import PolicyError

class SnapshotTests(unittest.TestCase):
    def test_bounded_snapshot_and_selection(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"v1"
            store=BridgeGrantStore(root,clock=lambda:100)
            with self.assertRaises(PolicyError):store.snapshot_local(["browser.chrome"])
            self.assertFalse(root.exists())
            a=store.issue_local("browser.chrome",["downloads.read"],confirmed=True)
            b=store.issue_local("browser.chromium",["downloads.read"],confirmed=True)
            data=store.snapshot_local(["browser.chrome"])
            self.assertEqual([g["profileRef"] for g in data],[a["profileRef"]])
            self.assertEqual(len(data[0]["key"]),64)
            self.assertEqual(len(store.snapshot_local(["browser.chrome","browser.chromium"])),2)
            with self.assertRaises(PolicyError):store.snapshot_local(["browser.chrome","browser.chromium"],limit=1)
            path=root/(b["profileRef"]+".json")
            path.unlink();path.symlink_to("/etc/passwd")
            self.assertEqual(store.snapshot_local(["browser.chromium"]),[])
            store.revoke_local(a["profileRef"])
            self.assertEqual(store.snapshot_local(["browser.chrome"]),[])
            for i in range(129):(root/f"unrelated-{i}").touch()
            with self.assertRaises(PolicyError):store.snapshot_local(["browser.chrome"])
    def test_page_scope_is_independent(self):
        with tempfile.TemporaryDirectory() as d:
            store=BridgeGrantStore(Path(d)/"v1",clock=lambda:100)
            with self.assertRaises(PolicyError):store.issue_local("browser.chrome",["pages.preview"],confirmed=True)
            with self.assertRaises(PolicyError):store.issue_local("page.chrome",["downloads.read"],confirmed=True)
            a=store.issue_local("page.chrome",["pages.preview"],confirmed=True)
            self.assertEqual(store.authorize(a["profileRef"],"page.chrome",a["generation"],"pages.preview")["scopes"],["pages.preview"])
            self.assertEqual(store.snapshot_local(["browser.chrome"]),[])
    def test_private_reader(self):
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,XDG_CONFIG_HOME=d)
            store=BridgeGrantStore(Path(d)/"liquid-shell"/"bridge-grants"/"v1")
            a=store.issue_local("browser.chrome",["downloads.read"],confirmed=True)
            cmd=[sys.executable,"-I","-B",str(ROOT/"integrations/native-host/grant_snapshot.py")]
            r=subprocess.run(cmd+["browser.chrome"],env=env,capture_output=True,check=True,timeout=3)
            self.assertEqual(json.loads(r.stdout)["grants"][0]["profileRef"],a["profileRef"])
            self.assertEqual(r.stderr,b"")
            r=subprocess.run(cmd+["unknown"],env=env,capture_output=True,timeout=3)
            self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,b"")
if __name__=="__main__":unittest.main()
