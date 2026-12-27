import os
from pathlib import Path
import tempfile
import unittest
from p2p_calibration_ipv4 import write_plan,read_plan,restore
from p2p_helper_ipc import Blocked
class Base:
    name="fixture";index=7
    def down(self,n,i):return (n,i)==(self.name,self.index)
class Fwd:
    def __init__(self,value):self.value=value;self.writes=[]
    def read(self):return self.value
    def write(self,v):self.value=v;self.writes.append(v);return True
class Tests(unittest.TestCase):
    def test_plan_private_exact_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/("liquidsend-p2p-"+"a"*32);directory.mkdir(mode=0o700)
            write_plan(directory,"fixture",7,1,_uid=os.getuid(),_run_root=root)
            self.assertEqual(read_plan(directory,_uid=os.getuid(),_run_root=root),("fixture",7,1))
            self.assertEqual((directory/"owned-l2-ipv4-plan.json").stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):write_plan(directory,"fixture",7,0,_uid=os.getuid(),_run_root=root)
        f=Fwd(0);self.assertTrue(restore(("fixture",7,1),Base(),f));self.assertEqual(f.writes,[1])
    def test_refuse_foreign_interface_or_foreign_value(self):
        f=Fwd(0)
        with self.assertRaises(Blocked):restore(("other",7,1),Base(),f)
        self.assertEqual(f.writes,[])
        f=Fwd(2)
        with self.assertRaises(Blocked):restore(("fixture",7,1),Base(),f)
        self.assertEqual(f.writes,[])
