import unittest
from p2p_calibration_go import test_go,parse_go_event
from p2p_calibration_evidence import Evidence,CASES
from isolated_p2p_control import Blocked

EVENT=b'<3>P2P-GROUP-STARTED fixture GO ssid="DIRECT-Ab-fixture" freq=2412 passphrase="FAKE-only-123" go_dev_addr=02:00:00:00:00:01'
class Lease:
    def __init__(self):self.ok=True;self.restored=True;self.verify=True
    def isolated_owned(self):return self.ok
    def watchdog_ready(self):return self.ok
    def verify_go(self,*args):return "02:00:00:00:00:02" if self.verify else None
    def cleaned(self):return self.restored
class Ctrl:
    def __init__(self,event=EVENT):self.event_data=event;self.cmd=[];self.terminated=False
    def request(self,data):
        self.cmd.append(data)
        return {b"LIST_NETWORKS":b"network id / ssid / bssid / flags",b"GET update_config":b"0"}.get(data,b"OK")
    def event(self,deadline):return self.event_data
    def terminate_owned(self):self.terminated=True
class Tests(unittest.TestCase):
    def test_ephemeral_go_no_secret_command(self):
        c=Ctrl()
        with test_go(c,armed=True,lease=Lease(),frequency=2412) as peer:
            self.assertEqual(peer.freq,2412);self.assertNotIn("fixture",repr(peer))
            self.assertEqual(peer.go_bssid,"02:00:00:00:00:02")
        self.assertTrue(c.terminated)
        self.assertEqual(c.cmd,[b"LIST_NETWORKS",b"SET update_config 0",b"GET update_config",b"P2P_GROUP_ADD freq=2412",b"P2P_GROUP_REMOVE fixture"])
        self.assertNotIn(b"FAKE-only-123",b" ".join(c.cmd))
    def test_no_arm_no_mutation(self):
        c=Ctrl()
        with self.assertRaises(Blocked):
            with test_go(c,lease=Lease(),frequency=2412):pass
        self.assertEqual(c.cmd,[])
    def test_wrong_role_persistent_duplicate_and_cleanup(self):
        for raw in (EVENT.replace(b" GO ",b" client "), EVENT+b" [PERSISTENT]",EVENT+b" freq=2412"):
            c=Ctrl(raw)
            with self.assertRaises(Blocked):
                with test_go(c,armed=True,lease=Lease(),frequency=2412):pass
            self.assertTrue(c.terminated)
        l=Lease();l.restored=False;c=Ctrl()
        with self.assertRaises(Blocked):
            with test_go(c,armed=True,lease=l,frequency=2412):pass
    def test_observations_never_issue_host_certificate(self):
        e=Evidence("a"*64)
        for c in CASES:self.assertTrue(e.observe(c,same_base_client=c=="normal",continuous_observer=True,exact_cleanup=True,baseline_restored=True,within_budget=True))
        x=e.isolated_l2_summary()
        self.assertTrue(x["same_base_client"]);self.assertEqual(x["scope"],"synthetic")
        with self.assertRaises(RuntimeError):e.admission_certificate()
        e.observe("normal",same_base_client=True,continuous_observer=False,exact_cleanup=True,baseline_restored=True,within_budget=True)
        self.assertFalse(e.isolated_l2_summary()["all_restored"])
