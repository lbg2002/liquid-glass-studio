import os,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"integrations/native-host"))
from match_path import match_key,match_tag
class Tests(unittest.TestCase):
    def test_exact_native_path(self):
        with tempfile.TemporaryDirectory() as d:
            key=match_key("01"*32,"ab"*16)
            p=Path(d)/"Report.pdf"
            tag=match_tag(key,d,str(p));self.assertEqual(len(tag),64)
            p.touch();self.assertEqual(match_tag(key,d,str(p)),tag)
            self.assertNotEqual(match_tag(key,d,d+"/report.pdf"),tag)
            self.assertIsNone(match_tag(key,d,d+"/../Report.pdf"))
            self.assertIsNone(match_tag(key,d,d+"/nested/Report.pdf"))
            self.assertIsNone(match_tag(key,d,"/tmp/Report.pdf"))
            p.unlink();p.symlink_to("/etc/passwd")
            self.assertIsNone(match_tag(key,d,str(p)))
            p.unlink();p.mkdir();self.assertIsNone(match_tag(key,d,str(p)))
            self.assertNotEqual(match_key("01"*32,"ac"*16),key)
    def test_root_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"real";root.mkdir()
            alias=Path(d)/"alias";alias.symlink_to(root,target_is_directory=True)
            self.assertIsNone(match_tag("01"*32,str(alias),str(alias/"x")))
if __name__=="__main__":unittest.main()
