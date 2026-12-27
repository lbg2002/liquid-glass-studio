"""Default-closed backend import and no privileged or real I/O without proof."""
import unittest
from unittest.mock import patch
from same_base_helper_session import session,Blocked
import same_base_helper_session as n
class Test(unittest.TestCase):
    def test_no_implicit_execution(self):
        for armed,proof in ((False,False),(True,False)):
            with patch.object(n,"verify_install",side_effect=AssertionError),patch.object(n,"PrivateSupplicant",side_effect=AssertionError):
                with self.assertRaises(Blocked),session(armed=armed,same_base_runtime_certified=proof,device="x",base="fixture",index=3,
                 local_mac="02:00:00:00:00:01",ssid=b"DIRECT-test",psk=b"test-only",offered_mac="02:00:00:00:00:02",
                 ap_bssid="02:00:00:00:00:02",frequency=5180,port=123):pass
