import os
import tempfile
from pathlib import Path
import unittest
from p2p_owner_plan import write_owner,read_owner
class Tests(unittest.TestCase):
    def test_exact_plan_only(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);d=root/"liquidsend-p2p-0123456789abcdef0123456789abcdef";d.mkdir(mode=0o700)
            p=dict(device="/org/freedesktop/NetworkManager/Devices/3",base="fixture",index=3,local_mac="02:00:00:00:00:01",hardware_identity="a"*64)
            write_owner(d,p,_uid=os.getuid(),_run_root=root)
            self.assertEqual(read_owner(d,_uid=os.getuid(),_run_root=root),p)
            self.assertEqual((d/"owned-base-plan.json").stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):write_owner(d,p,_uid=os.getuid(),_run_root=root)
