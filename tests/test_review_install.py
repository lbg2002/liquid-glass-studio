import os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"sdk")]
from liquid_island.maintenance import Maintenance,REPO
from local_install import transaction,desired,read,replace,Conflict
class Install(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.home=Path(t.name);self.entries=desired(ROOT,self.home)
    def snapshot(self):return {p:read(p,self.home) for p in self.entries}
    def test_entrypoints_keep_maintenance_clean(self):
        # Test the actual shell entry points with the current source file modes.
        # Use a disposable Git checkout and no access to a desktop session.
        root=self.home/"checkout"
        for name in (".gitignore","install.sh","uninstall.sh","scripts/local_install.py","app/drop_hub.py"):
            (root/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/name,root/name)
        for name in ("bin","assets","extension/schemas"):
            shutil.copytree(ROOT/name,root/name)
        env={"HOME":str(self.home),"PATH":os.defpath,"GIT_CONFIG_NOSYSTEM":"1"}
        def git(*args):
            return subprocess.check_output(["git",*args],cwd=root,env=env,text=True).strip()
        git("init","-q")
        git("config","core.filemode","true")
        git("remote","add","origin",REPO)
        git("add",".")
        git("-c","user.name=QA","-c","user.email=qa@example.invalid","commit","-qm","fixture")
        manager=Maintenance(root)
        head=manager.clean()
        tools=self.home/"tools";tools.mkdir()
        for name in ("bash","dirname","glib-compile-schemas"):
            (tools/name).symlink_to(shutil.which(name))
        env["PATH"]=str(tools)  # Never call the user's gnome-extensions on uninstall.
        def run(script):
            return subprocess.run(["./"+script],cwd=root,env=env,capture_output=True,text=True)
        hub=self.home/".local/bin/liquid-drop-hub"
        for attempt in (1,2):
            result=run("install.sh")
            self.assertEqual(result.returncode,0,result.stderr)
            if attempt==2:self.assertIn("(0 changes)",result.stdout)
            self.assertTrue(os.access(hub,os.X_OK))
            self.assertEqual(manager.clean(),head)
        result=run("uninstall.sh")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(os.path.lexists(hub))
        self.assertEqual(manager.clean(),head)
        # An archive missing executable bits must not be rewritten silently.
        source=root/"app/drop_hub.py"
        source.chmod(0o644)
        result=run("install.sh")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Expected executable source",result.stderr)
        self.assertFalse(os.access(source,os.X_OK))
        self.assertFalse(os.path.lexists(hub))
    def test_idempotent_and_preserve_modified(self):
        self.assertGreater(transaction(ROOT,self.home,"install"),0)
        self.assertEqual(transaction(ROOT,self.home,"install"),0)
        path=self.home/".local/bin/liquid-ctl";path.unlink();path.write_text("foreign")
        before=self.snapshot()
        with self.assertRaises(Conflict):transaction(ROOT,self.home,"uninstall")
        with self.assertRaises(Conflict):transaction(ROOT,self.home,"install")
        self.assertEqual(before,self.snapshot())
    def test_preflight_foreign_and_directory(self):
        path=self.home/".local/bin/liquid-ctl";path.parent.mkdir(parents=True);path.write_text("foreign")
        with self.assertRaises(Conflict):transaction(ROOT,self.home,"install")
        self.assertEqual(path.read_text(),"foreign")
        self.assertFalse((self.home/".local/bin/liquid-shell").exists())
        path.unlink();path.mkdir()
        with self.assertRaises(Conflict):transaction(ROOT,self.home,"install")
        self.assertEqual(list(path.iterdir()),[])
    def test_foreign_parent_symlink(self):
        with tempfile.TemporaryDirectory() as other:
            (self.home/".local").symlink_to(other)
            with self.assertRaises(Conflict):transaction(ROOT,self.home,"install")
            self.assertEqual(list(Path(other).iterdir()),[])
    def test_rollback_and_uninstall(self):
        count=0
        def fail(p,old,new,home):
            nonlocal count
            count+=1
            if count==4:raise OSError("fixture")
            replace(p,old,new,home)
        with self.assertRaises(OSError):transaction(ROOT,self.home,"install",write=fail)
        self.assertTrue(all(v is None for v in self.snapshot().values()))
        transaction(ROOT,self.home,"install")
        transaction(ROOT,self.home,"uninstall")
        self.assertTrue(all(v is None for v in self.snapshot().values()))
    def test_legacy_exact(self):
        for p,value in self.entries.items():replace(p,None,value,self.home)
        transaction(ROOT,self.home,"install")
        transaction(ROOT,self.home,"uninstall")
        self.assertTrue(all(v is None for v in self.snapshot().values()))
if __name__=="__main__":unittest.main()
