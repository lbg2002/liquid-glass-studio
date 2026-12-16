import json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from release_guard import validate,verify_run,Blocked
class Guard(unittest.TestCase):
    def test_release_diff_and_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def git(*a):
                return subprocess.check_output(["git","-C",d,*a],text=True,stderr=subprocess.STDOUT).strip()
            def write(p,value):
                dest=root/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(value)
            def commit():
                git("add",".");git("commit","-m","test")
            git("init","-q");git("config","user.email","test@example.invalid");git("config","user.name","Test")
            write("extension/metadata.json",json.dumps(dict(version=1,**{"version-name":"3.2.2"},uuid="test")))
            write("extension/extension.js","old");commit();candidate=git("rev-parse","HEAD")
            with self.assertRaises(Blocked):validate(root,"3.3.0")
            write("extension/metadata.json",json.dumps(dict(version=2,**{"version-name":"3.3.0"},uuid="test")))
            write("docs/RELEASE-3.3.0.md","notes")
            m=dict(version="3.3.0",approved=True,candidate=candidate,ciRun=123,
                acceptance={f"A{i:02d}":dict(result="pass",evidence="synthetic fixture") for i in range(1,14)},
                excludedPackages=["LB-11","LB-12"],desktopVerified=True,powerVerified=True,rollbackVerified=True)
            path="docs/release-evidence/3.3.0.json"
            write(path,json.dumps(m));commit()
            self.assertEqual(validate(root,"3.3.0"),(candidate,123))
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
