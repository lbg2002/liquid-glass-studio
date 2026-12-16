import json
import tempfile
import unittest
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island.browser_pairing import BrowserPairing
from liquid_island.bridge_policy import BridgeGrantStore
from liquid_island.policy import PolicyError
ORIGIN="chrome-extension://"+"a"*32+"/"
OTHER="chrome-extension://"+"b"*32+"/"

class PairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.now=100
        self.store=BridgeGrantStore(self.root/"grants",clock=lambda:self.now)
        self.p=BrowserPairing(self.root/"pairs",self.store,clock=lambda:self.now)
    def begin(self,adapter="browser.chrome"):
        return self.p.begin_local(adapter,ORIGIN,confirmed=True)["code"]
    def redeem(self,code,adapter="browser.chrome",origin=ORIGIN):
        return self.p.redeem(adapter,origin,code)["token"]
    def test_explicit_and_single_use(self):
        with self.assertRaises(PolicyError):self.p.begin_local("browser.chrome",ORIGIN)
        self.assertFalse((self.root/"pairs").exists())
        code=self.begin()
        self.assertFalse((self.root/"grants").exists())
        with self.assertRaises(PolicyError):self.redeem(code,"browser.chromium")
        with self.assertRaises(PolicyError):self.redeem(code,origin=OTHER)
        token=self.redeem(code)
        self.assertEqual(len(token),64)
        with self.assertRaises(PolicyError):self.redeem(code)
        grant=self.p.authorize("browser.chrome",ORIGIN,token)
        self.assertEqual(grant["scopes"],["downloads.read"])
        for path in (self.root/"pairs").glob("*.json"):
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            data=path.read_text()
            self.assertNotIn(token,data)
            self.assertNotIn(grant["key"],data)
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",OTHER,token)
        with self.assertRaises(PolicyError):self.p.authorize("browser.chromium",ORIGIN,token)
        with self.assertRaises(PolicyError):self.p.revoke_local(token)
        self.assertTrue(self.p.revoke_local(token,confirmed=True))
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",ORIGIN,token)
    def test_expiry_and_independent_profiles(self):
        code=self.begin()
        self.now+=121
        with self.assertRaises(PolicyError):self.redeem(code)
        a=self.redeem(self.begin())
        b=self.redeem(self.begin())
        ga=self.p.authorize("browser.chrome",ORIGIN,a)
        gb=self.p.authorize("browser.chrome",ORIGIN,b)
        self.assertNotEqual(ga["profileRef"],gb["profileRef"])
        self.store.revoke_local(ga["profileRef"])
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",ORIGIN,a)
        self.assertEqual(self.p.authorize("browser.chrome",ORIGIN,b)["profileRef"],gb["profileRef"])
        self.now=gb["expiresAt"]+1
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",ORIGIN,b)
    def test_explicit_match_grant(self):
        code=self.p.begin_local('browser.chrome',ORIGIN,confirmed=True,match=True)['code']
        token=self.redeem(code)
        self.assertEqual(set(self.p.authorize('browser.chrome',ORIGIN,token)['scopes']),{'downloads.read','downloads.match'})
        token2=self.redeem(self.begin())
        self.assertEqual(self.p.authorize('browser.chrome',ORIGIN,token2)['scopes'],['downloads.read'])
    def test_adapter_revoke_independent_of_manifest(self):
        a=self.redeem(self.begin())
        b=self.redeem(self.begin("browser.chromium"),"browser.chromium")
        self.begin()
        self.assertEqual(self.p.revoke_adapter_local("browser.chrome",confirmed=True),2)
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",ORIGIN,a)
        self.assertEqual(self.p.authorize("browser.chromium",ORIGIN,b)["adapterId"],"browser.chromium")
    def test_diagnostic_read_only_and_redacted(self):
        self.assertEqual(self.p.status_local("browser.chrome")["authorized"],0)
        self.assertFalse((self.root/"pairs").exists())
        self.begin()
        a=self.redeem(self.p.begin_local("browser.chrome",ORIGIN,confirmed=True,match=True)["code"])
        self.redeem(self.begin("browser.chromium"),"browser.chromium")
        grant=self.p.authorize("browser.chrome",ORIGIN,a)
        status=self.p.status_local("browser.chrome")
        self.assertEqual(status,{"pending":1,"authorized":1,"expired":0,"invalid":0,"match":1})
        self.assertNotIn(a,json.dumps(status))
        self.assertNotIn(grant["profileRef"],json.dumps(status))
        self.store.revoke_local(grant["profileRef"])
        self.assertEqual(self.p.status_local("browser.chrome")["invalid"],1)
        self.now+=121
        self.assertEqual(self.p.status_local("browser.chrome")["expired"],1)
        self.assertEqual(self.p.status_local("browser.chromium")["authorized"],1)
    def test_symlink_and_corruption(self):
        token=self.redeem(self.begin())
        path=next((self.root/"pairs").glob("binding-*.json"))
        path.unlink();path.symlink_to("/etc/passwd")
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",ORIGIN,token)
        path.unlink();path.write_text('{"v":1,"v":1}');path.chmod(0o600)
        with self.assertRaises(PolicyError):self.p.authorize("browser.chrome",ORIGIN,token)

if __name__=="__main__":unittest.main()
