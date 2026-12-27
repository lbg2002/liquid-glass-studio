"""Synthetic watchdog data; no actual sysctl access."""
import os
import tempfile
import unittest
from pathlib import Path
import base_iface_ipv6_state as n
class Test(unittest.TestCase):
    def test_manifest_and_partial_cleanup(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);d=root/"liquidsend-p2p-0123456789abcdef0123456789abcdef";d.mkdir(mode=0o700)
            self.assertTrue(n.write_plan(d,"fixture",3,n.KEYS,(2,0),n.TARGET,_uid=os.getuid(),_run_root=root))
            plan=n.read_plan(d,_uid=os.getuid(),_run_root=root)
            self.assertEqual(plan,("fixture",3,(2,0)))
            state={"accept_ra":0,"disable_ipv6":1}
            self.assertTrue(n.restore_plan(plan,armed=True,owned=lambda *a:True,down=lambda *a:True,
                read=lambda _,k:state[k],write=lambda _,k,v:state.__setitem__(k,v) is None))
            self.assertEqual(state,{"accept_ra":2,"disable_ipv6":0})
    def test_unowned_and_foreign_state_refuse(self):
        plan=("fixture",3,(2,0))
        with self.assertRaises(n.Blocked):
            n.restore_plan(plan,armed=True,owned=lambda *a:False,down=lambda *a:True,
                read=lambda *a:self.fail(),write=lambda *a:self.fail())
        state={"accept_ra":1,"disable_ipv6":0}
        with self.assertRaises(n.Blocked):
            n.restore_plan(plan,armed=True,owned=lambda *a:True,down=lambda *a:True,
                read=lambda _,k:state[k],write=lambda *a:self.fail())
    def test_global_names_never_accepted(self):
        for name in ("all","default","lo","../foreign"):
            with self.assertRaises(n.Blocked):n._validate({"version":1,"iface":name,"index":3,"original":[2,0]})
