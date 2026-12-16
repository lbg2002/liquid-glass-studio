import hashlib,json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from release_guard import validate,verify_run,version_key,Blocked
class Guard(unittest.TestCase):
    def test_version_order(self):
        self.assertGreater(version_key("3.10.0"),version_key("3.9.9"))
        self.assertGreater(version_key("4.0.0"),version_key("3.99.99"))
        self.assertEqual(version_key("99999.99999.99999"),(99999,99999,99999))
        for value in (None,3,"3.2","03.2.2","3.02.2","3.2.02","3.2.2-rc","3.2.2/",
                      "100000.0.0","3.100000.0","3.2.100000"):
            with self.subTest(value=value),self.assertRaises(Blocked):version_key(value)

    def test_release_diff_and_evidence(self):
        self.check_release("3.2.2")

    def test_visible_version_must_advance_even_when_counter_increases(self):
        for old in ("3.3.0","3.10.0","4.0.0"):
            with self.subTest(old=old),self.assertRaisesRegex(Blocked,"version not advanced"):
                self.check_release(old)

    def check_release(self,old):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def git(*a):
                return subprocess.check_output(["git","-C",d,*a],text=True,stderr=subprocess.STDOUT).strip()
            def write(p,value):
                dest=root/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(value)
            def commit():
                git("add",".");git("commit","-m","test")
            git("init","-q");git("config","user.email","test@example.invalid");git("config","user.name","Test")
            write("extension/metadata.json",json.dumps(dict(version=1,**{"version-name":old},uuid="test")))
            evidence="docs/app-integration/evidence/fixture.md"
            write(evidence,"synthetic fixture")
            defaults={"island-bridge-enabled":"false","island-bridge-calendar-shared":"false",
                      "island-bridge-calendar-sources":"[]","island-bridge-system-tasks":"false",
                      "island-bridge-adapters":"[]","island-bridge-prefs":"'{}'"}
            write("extension/schemas/org.gnome.shell.extensions.liquid-glass-studio.gschema.xml",
                  "<schemalist><schema>"+"".join(f'<key name="{k}"><default>{v}</default></key>' for k,v in defaults.items())+"</schema></schemalist>")
            write("extension/extension.js","old");commit();candidate=git("rev-parse","HEAD")
            with self.assertRaises(Blocked):validate(root,"3.3.0")
            write("extension/metadata.json",json.dumps(dict(version=2,**{"version-name":"3.3.0"},uuid="test")))
            write("docs/RELEASE-3.3.0.md","notes")
            m=dict(version="3.3.0",approved=True,candidate=candidate,ciRun=123,
                acceptance={f"A{i:02d}":dict(result="pass",evidence=evidence,candidate=candidate,
                    sha256=hashlib.sha256(b"synthetic fixture").hexdigest(),
                    environment=dict(os="fixture",session="isolated",method="synthetic")) for i in range(1,14)},
                excludedPackages=["LB-11","LB-12"],desktopVerified=True,powerVerified=True,rollbackVerified=True)
            path="docs/release-evidence/3.3.0.json"
            write(path,json.dumps(m));commit()
            self.assertEqual(validate(root,"3.3.0"),(candidate,123))
            row=m["acceptance"]["A01"]
            for key,value in (("evidence","docs/app-integration/evidence/missing.md"),("evidence","../outside.md"),
                              ("sha256","0"*64),("candidate","0"*40),("environment",{})):
                original=row[key];row[key]=value;write(path,json.dumps(m));commit()
                with self.assertRaises(Blocked):validate(root,"3.3.0")
                row[key]=original
            m["excludedPackages"].append("LB-14");write(path,json.dumps(m));commit()
            with self.assertRaises(Blocked):validate(root,"3.3.0")
            m["excludedPackages"].pop()
            m["acceptance"]["A12"]["result"]="blocked";write(path,json.dumps(m));commit()
            with self.assertRaises(Blocked):validate(root,"3.3.0")
            m["acceptance"]["A12"]["result"]="pass";write(path,json.dumps(m));write("extension/extension.js","changed");commit()
            with self.assertRaises(Blocked):validate(root,"3.3.0")
    def test_ci_identity(self):
        r=dict(id=1,head_sha="a"*40,head_branch="main",status="completed",conclusion="success",event="push",path=".github/workflows/ci.yml")
        verify_run("a"*40,1,r)
        for key,value in (("head_sha","b"*40),("conclusion","failure"),("head_branch","other")):
            with self.assertRaises(Blocked):verify_run("a"*40,1,{**r,key:value})
if __name__=="__main__":unittest.main()
