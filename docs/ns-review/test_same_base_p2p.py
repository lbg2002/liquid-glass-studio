"""Offline same-base P2P contract tests; mock private sockets only."""
import unittest
from same_base_p2p import configure_private_controls,validate_group_snapshot,Blocked
class Test(unittest.TestCase):
    def test_configures_each_private_socket_then_verifies(self):
        class Ctrl:
            def __init__(self):self.seen=[]
            def request(self,cmd):
                self.seen.append(cmd)
                if cmd.startswith(b"SET "):return b"OK\n"
                return b"1\n" if b"p2p_no_group_iface" in cmd else b"0\n"
        one,two=Ctrl(),Ctrl()
        self.assertTrue(configure_private_controls([one,two],armed=True,owner=lambda:True))
        self.assertEqual(one.seen,two.seen)
        self.assertEqual(one.seen,[b"SET update_config 0",b"GET update_config",b"SET p2p_no_group_iface 1",b"GET p2p_no_group_iface",b"SET p2p_device_random_mac_addr 0",b"GET p2p_device_random_mac_addr",b"SET p2p_interface_random_mac_addr 0",b"GET p2p_interface_random_mac_addr"])
    def test_failed_readback(self):
        class C:
            def request(self,c):return b"OK" if c.startswith(b"SET") else b"0"
        with self.assertRaises(Blocked):configure_private_controls([C()],armed=True,owner=lambda:True)
    def test_proves_exact_existing_client_not_sta(self):
        kw=dict(base="fixture",index=2,group="fixture",role="client",actual_type="P2P-client",actual_index=2,
                ssid=b"DIRECT-test",bssid="02:00:00:00:00:01",freq=5180,expected_ssid=b"DIRECT-test",
                expected_bssid="02:00:00:00:00:01",expected_freq=5180,phy_data_ifaces=["fixture"])
        self.assertTrue(validate_group_snapshot(**kw))
        for x in (dict(actual_type="managed"),dict(role="GO"),dict(group="p2p-fixture"),dict(actual_index=3),
                  dict(phy_data_ifaces=["fixture","p2p-other"]),dict(freq=5200),dict(bssid="02:00:00:00:00:02")):
            with self.assertRaises(Blocked):validate_group_snapshot(**(kw|x))
