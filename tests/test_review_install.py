import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from local_install import transaction,desired,read,replace,Conflict
class Install(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.home=Path(t.name);self.entries=desired(ROOT,self.home)
    def snapshot(self):return {p:read(p,self.home) for p in self.entries}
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
