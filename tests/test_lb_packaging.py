import sys,tempfile,unittest,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"app"),str(ROOT/"integrations/browser")]
from liquid_island.browser_components import BrowserComponents
from liquid_island.browser_pairing import FIREFOX_ID
from liquid_island.policy import PolicyError
from browser_packaging import classify
from build_browser import build
class Packaging(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(classify("browser.chromium","chromium_chromium.desktop","/snap/bin/chromium %U"),"snap")
        self.assertEqual(classify("browser.firefox","org.mozilla.firefox.desktop","flatpak run org.mozilla.firefox"),"flatpak-candidate")
        self.assertEqual(classify("browser.edge","microsoft-edge.desktop","/usr/bin/microsoft-edge-stable %U"),"native-candidate")
        self.assertEqual(classify("browser.chrome","other.desktop","sh -c something"),"unknown")
    def test_manifests_and_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);c=BrowserComponents(root/"config",ROOT,home=root)
            origin="chrome-extension://"+"a"*32+"/"
            for adapter,ident in (("browser.edge",origin),("browser.firefox",FIREFOX_ID)):
                p=c.install(adapter,ident,confirmed=True,native_verified=True)
                m=json.loads(Path(p["manifest"]).read_text())
                self.assertEqual(m["allowed_extensions" if adapter=="browser.firefox" else "allowed_origins"],[ident])
                self.assertEqual(c.verify(adapter),ident)
                code=c.begin_pairing(adapter,confirmed=True)["code"]
                token=c.pairing.redeem(adapter,ident,code)["token"]
                self.assertEqual(c.pairing.authorize(adapter,ident,token)["adapterId"],adapter)
                self.assertTrue(c.remove(adapter,confirmed=True))
                with self.assertRaises(PolicyError):c.pairing.authorize(adapter,ident,token)
            with self.assertRaises(PolicyError):c.preview("browser.firefox",origin)
            with self.assertRaises(PolicyError):c.preview("browser.edge",FIREFOX_ID)
    def test_build(self):
        with tempfile.TemporaryDirectory() as d:
            for channel in ("chrome","chromium","edge","firefox"):
                dest=build(channel,Path(d)/channel)
                m=json.loads((dest/"manifest.json").read_text())
                self.assertEqual(m["permissions"],["downloads","storage"])
                self.assertNotIn("host_permissions",m)
                self.assertEqual(m["incognito"],"not_allowed")
                if channel=="firefox":self.assertEqual(m["browser_specific_settings"]["gecko"]["id"],FIREFOX_ID)
                else:self.assertIn("service_worker",m["background"])
                with self.assertRaises(FileExistsError):build(channel,dest)
if __name__=="__main__":unittest.main()
