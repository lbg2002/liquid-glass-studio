"""Synthetic single existing interface only. No actual /proc/sys or network."""
import unittest
from base_iface_ipv6_guard import guarded_ipv6,Blocked
class Tests(unittest.TestCase):
    def case(self,armed=True,proved=True,fail=False,foreign=False):
        data={"accept_ra":2,"disable_ipv6":0};events=[]
        def rd(iface,key):
            self.assertEqual(iface,"fixture");return data[key]
        def wr(iface,key,value):
            self.assertEqual(iface,"fixture");events.append((key,value))
            data[key]=value;return not(fail and key=="disable_ipv6" and value==1)
        def run():
            with guarded_ipv6(armed=armed,same_base_proven=proved,iface="fixture",index=2,
                         owner=lambda *x:True,down=lambda *x:True,read=rd,write=wr,
                         register_watchdog=lambda *x:events.append("armed") or True,
                         read_host_baseline=lambda:"unchanged") as guard:
                self.assertTrue(guard())
                if foreign:data["accept_ra"]=1
        if not armed or not proved or fail or foreign:
            with self.assertRaises(Blocked):run()
        else:run()
        if not armed or not proved:self.assertEqual(events,[])
        elif foreign:self.assertEqual(data["accept_ra"],1)
        else:
            self.assertEqual(events[0],"armed")
            self.assertEqual(data,{"accept_ra":2,"disable_ipv6":0})
    def test_unarmed(self):self.case(armed=False)
    def test_proof_gate(self):self.case(proved=False)
    def test_restore(self):self.case()
    def test_partial_failure(self):self.case(fail=True)
    def test_no_foreign_overwrite(self):self.case(foreign=True)
