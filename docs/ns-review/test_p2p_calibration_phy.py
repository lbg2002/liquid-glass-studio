import unittest
from p2p_calibration_phy import *
class Adapter:
    def __init__(self):self.spare=True;self.moved=False;self.calls=[];self.move_ok=True;self.return_ok=True;self.watchdog_ok=True
    def distinct_unused_spare(self,p):return self.spare
    def no_existing_network_owner(self,p):return True
    def namespaces_pinned(self,p):return True
    def isolated_empty(self,p):return True
    def arm_independent_return(self,p,cmd):self.calls.append(("arm",cmd));return time.monotonic()+100
    def journal_ready(self,p):return True
    def move_exact(self,p,cmd):self.calls.append(("move",cmd));self.moved=True;return self.move_ok
    def test_owns_exact_phy(self,p):return self.moved
    def host_baseline_intact(self,p):return True
    def stop_owned_children(self,p):self.calls.append(("stop",));return True
    def return_exact(self,p,cmd):
        self.calls.append(("return",cmd))
        if self.return_ok:self.moved=False
        return self.return_ok
    def home_owns_exact_phy(self,p):return not self.moved
    def wait_independent_return(self,p,end):
        self.calls.append(("watchdog",));self.moved=not self.watchdog_ok;return self.watchdog_ok
    def close_verified_pins(self,p):self.calls.append(("close",));return not self.moved
class Tests(unittest.TestCase):
    def setUp(self):
        self.p=Plan(Radio("phy1","a"*64,"fixture",4),Namespace("liquidsend-cal-home-"+"a"*32,1,10),Namespace("liquidsend-cal-test-"+"a"*32,1,11))
    def test_owned_order_and_command_scope(self):
        a=Adapter()
        with spare_radio(self.p,armed=True,owner_local=lambda:True,adapter=a):self.assertTrue(a.moved)
        self.assertFalse(a.moved);self.assertEqual([x[0] for x in a.calls],["arm","move","stop","return","close"])
        self.assertEqual(a.calls[1][1],self.p.moving_in());self.assertEqual(a.calls[3][1],self.p.moving_out())
    def test_blocks_sole_or_active_radio(self):
        a=Adapter();a.spare=False
        with self.assertRaises(Blocked):
            with spare_radio(self.p,armed=True,owner_local=lambda:True,adapter=a):pass
        self.assertEqual(a.calls,[])
    def test_partial_move_error_still_returns(self):
        a=Adapter();a.move_ok=False
        with self.assertRaises(Blocked):
            with spare_radio(self.p,armed=True,owner_local=lambda:True,adapter=a):pass
        self.assertFalse(a.moved)
    def test_failed_return_watchdog_and_unverified_keeps_pins(self):
        for ok in (True,False):
            a=Adapter();a.return_ok=False;a.watchdog_ok=ok
            try:
                with spare_radio(self.p,armed=True,owner_local=lambda:True,adapter=a):pass
            except Blocked:self.assertFalse(ok)
            self.assertIn(("watchdog",),a.calls)
            self.assertEqual(("close",) in a.calls,ok)
