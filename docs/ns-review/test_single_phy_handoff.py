"""Synthetic transaction, no actual network, root privileges or system NM."""
import unittest
from single_phy_handoff import handoff,Blocked

class FakeClock:
    t=10.
    def now(self):return self.t
    def sleep(self,n):self.t+=n

class TestHandoff(unittest.TestCase):
    def run_case(self,mode):
        clock=FakeClock();events=[]
        class NM:
            def snapshot(self):events.append("baseline");return ("old-uuid",("fixture",1,"02:00:00:00:00:01"),"a"*64)
            def checkpoint(self):events.append("checkpoint");return "cp"
            def release(self,baseline):events.append("release")
            def released(self):return True
            def rollback(self,path):events.append("rollback");return True
            def restored(self,baseline):
                events.append("sample")
                return "rollback" in events and (mode!="flap" or events.count("sample")!=4)
        class Helper:
            def prepare(self,link):events.append("prepare");return clock.now()+60
            def release_verified(self,link):events.append("verify_release");return mode!="shared"
            def join_known_group(self):events.append("join");return "lease"
            def guard(self):return True
            def stop_owned(self):events.append("stop_owned");return mode!="crash"
            def watchdog_gone(self):events.append("watchdog");return True
        class Journal:
            def write(self,state,digest):events.append(state)
        def run():
            with handoff(NM(),Helper(),armed=mode!="unarmed",owner_local=lambda:True,
                         local_mac="02:00:00:00:00:01",journal=Journal(),now=clock.now,sleep=clock.sleep):
                events.append("lease")
                if mode=="crash":raise RuntimeError("synthetic receiver failure")
        if mode=="unarmed":
            with self.assertRaises(Blocked):run()
            self.assertEqual(events,[]);return
        if mode=="shared":
            with self.assertRaises(Blocked) as e:run()
            self.assertEqual(str(e.exception),"SharedOwnershipNotReleased");self.assertNotIn("join",events)
        elif mode=="crash":
            with self.assertRaises(RuntimeError):run()
            self.assertLess(events.index("watchdog"),events.index("rollback"))
        else:run();self.assertIn("lease",events)
        self.assertLess(events.index("prepare"),events.index("checkpoint"))
        self.assertLess(events.index("checkpoint"),events.index("release"))
        self.assertLess(events.index("stop_owned"),events.index("rollback"))
        self.assertEqual(events[-1],"restored")
        if mode=="flap":self.assertGreaterEqual(events.count("sample"),9)
    def test_transient_match_cannot_complete_recovery(self):self.run_case("flap")
    def test_unarmed_inert(self):self.run_case("unarmed")
    def test_ownership_order(self):self.run_case("success")
    def test_shared_ownership_detected(self):self.run_case("shared")
    def test_crash_watchdog_before_rollback(self):self.run_case("crash")
