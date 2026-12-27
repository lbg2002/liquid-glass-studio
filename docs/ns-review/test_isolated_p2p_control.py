import unittest
from isolated_p2p_control import Peer,join,Blocked,group_event
class Fake:
    def __init__(self,event=b'<3>P2P-GROUP-STARTED fixture0 client freq=5180 psk=secret go_dev_addr=02:00:00:00:00:01'):self.calls=[];self.e=event;self.dead=False
    def request(self,c):
        self.calls.append(c)
        if c==b'LIST_NETWORKS':return b'network id / ssid / bssid / flags\n'
        if c==b'ADD_NETWORK':return b'0\n'
        return b'OK\n'
    def event(self,deadline):return self.e
    def terminate_owned(self):self.dead=True
peer=Peer(b'DIRECT-fixture',b'fixture-only-psk','02:00:00:00:00:01','02:00:00:00:00:02',5180)
class Tests(unittest.TestCase):
    def run_join(self,c,armed=True,verify=True):
        with join(c,peer,armed=armed,owner_guard=lambda:True,verify_group=lambda *a:verify,
                  verify_clean=lambda:c.dead):pass
    def test_disabled(self):
        c=Fake()
        with self.assertRaises(Blocked):self.run_join(c,False)
        self.assertEqual(c.calls,[])
    def test_owned(self):
        c=Fake(); self.run_join(c)
        self.assertTrue(c.dead)
        self.assertTrue(any(x.startswith(b'P2P_GROUP_ADD persistent=0 freq=5180 go_bssid=') for x in c.calls))
        self.assertEqual(c.calls.count(b'REMOVE_NETWORK 0'),1)
        self.assertIn(b'P2P_GROUP_REMOVE fixture0',c.calls)
        self.assertFalse(any(b'fixture-only-psk' in x for x in c.calls))
    def test_event_cannot_substitute_interface_address_or_frequency(self):
        for tail in (b"",b"freq=5180 go_dev_addr=02:00:00:00:00:02",
                     b"freq=2412 go_dev_addr=02:00:00:00:00:01",
                     b"freq=5180 go_dev_addr=02:00:00:00:00:01 freq=5180"):
            c=Fake(b"<3>P2P-GROUP-STARTED fixture0 client "+tail)
            with self.assertRaisesRegex(Blocked,"GroupIdentityMismatch"):
                self.run_join(c)
            self.assertTrue(c.dead)
            self.assertIn(b"REMOVE_NETWORK 0",c.calls)
    def test_wrong_role(self):
        c=Fake(b'P2P-GROUP-STARTED fixture0 GO psk=secret')
        with self.assertRaises(Blocked):self.run_join(c)
        self.assertTrue(c.dead);self.assertIn(b'REMOVE_NETWORK 0',c.calls)
    def test_wrong_peer(self):
        c=Fake()
        with self.assertRaises(Blocked):self.run_join(c,verify=False)
        self.assertTrue(c.dead)
    def test_event_not_logged(self):
        self.assertEqual(group_event(b'P2P-GROUP-STARTED fixture0 client passphrase=secret'),('fixture0','client'))

class TargetBss(unittest.TestCase):
    def fixture(self,dev=b'\x02\0\0\0\0\x03',cap=b'\0\1'):
        from p2p_ie_identity import OUI
        ssid=peer.ssid
        def attr(n,blob):return bytes([n])+len(blob).to_bytes(2,'little')+blob
        blob=OUI+attr(2,cap)+attr(15,dev+ssid)
        return bytes([0,len(ssid)])+ssid+bytes([221,len(blob)])+blob
    def query(self,c,scan=False):
        from isolated_p2p_control import targeted_bss
        return targeted_bss(c,ssid=peer.ssid,bssid=peer.go_bssid,offered_mac=peer.go_bssid,
                   freq=peer.freq,owner_guard=lambda:True,allow_directed_scan=scan)
    def fake(self,age=0,cap=b'\0\1',first=False):
        owner=self
        class C:
            calls=[]
            def request(self,c):
                self.calls.append(c)
                if c.startswith(b'SCAN'):return b'OK'
                if first and len(self.calls)==1:return b'FAIL'
                return (b'bssid='+peer.go_bssid.encode()+b'\nfreq=5180\nflags=[WPA2-PSK-CCMP][P2P]\nage='+str(age).encode()+
                         b'\nie='+owner.fixture(cap=cap).hex().encode())
            def event(self,deadline):return b'<3>CTRL-EVENT-SCAN-RESULTS'
        return C()
    def test_not_guess_mac(self):
        c=self.fake()
        self.assertEqual(self.query(c),'02:00:00:00:00:03')
        self.assertEqual(c.calls,[b'BSS '+peer.go_bssid.encode()])
    def test_bad_go(self):
        c=self.fake(cap=b'\0\0')
        with self.assertRaises(Blocked):self.query(c,True)
        self.assertEqual(len(c.calls),1)
    def test_stale(self):
        c=self.fake(age=60)
        with self.assertRaises(Blocked):self.query(c)
    def test_directed(self):
        c=self.fake(first=True);self.assertEqual(self.query(c,True),'02:00:00:00:00:03')
        self.assertEqual(len(c.calls),3)
        self.assertEqual(c.calls[1],b'SCAN freq=5180 ssid '+peer.ssid.hex().encode())
