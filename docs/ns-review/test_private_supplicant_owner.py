"""Mock ownership and lifecycle only; never launch a real supplicant."""
import unittest
from unittest.mock import patch
from pathlib import Path
from private_supplicant_owner import PrivateSupplicant,Blocked
import private_supplicant_owner as n

class Tests(unittest.TestCase):
    def test_disarmed(self):
        with patch.object(n,"supervised_deadline",side_effect=AssertionError):
            with self.assertRaises(Blocked):PrivateSupplicant(device="x",name="x",index=1,mac="x")
    def test_shared_ownership_refuses_before_start(self):
        with patch.object(n,"supervised_deadline",return_value=(Path("/run/fixture"),n.time.monotonic()+60)),             patch.object(n,"shared_released",return_value=False),patch.object(n.subprocess,"Popen",side_effect=AssertionError):
            s=PrivateSupplicant(armed=True,device="x",name="x",index=1,mac="x")
            with self.assertRaises(Blocked) as e:s.start()
            self.assertEqual(str(e.exception),"SharedOwnershipNotReleased")
    def test_root_required(self):
        with patch.object(n.os,"geteuid",return_value=1000):
            with self.assertRaises(Blocked) as e:n.supervised_deadline()
            self.assertEqual(str(e.exception),"PrivilegeRequired")

    def test_exact_address_family_allowlist(self):
        good=["AF_UNIX","AF_NETLINK","AF_INET","AF_INET6","AF_PACKET"]
        self.assertTrue(n.address_families_ok((True,good)))
        for v in ((False,good),(True,good[:-1]),(True,good+["AF_BLUETOOTH"]),(True,good+["AF_PACKET"])):
            self.assertFalse(n.address_families_ok(v))
