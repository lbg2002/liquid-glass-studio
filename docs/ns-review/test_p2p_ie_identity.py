import unittest
from owned_p2p import matches_go,OUI

peer=b'\x02\x01\x02\x03\x04\x05'
other=b'\x02\xaa\xaa\xaa\xaa\xaa'
ssid=b'DIRECT-fixture'
def attr(n,x):return bytes([n])+len(x).to_bytes(2,'little')+x
def ie(x):return bytes([221,len(x)+4])+OUI+x
cap=attr(2,b'\0\1')
class Tests(unittest.TestCase):
    def test_go_identifiers(self):
        for a in (attr(3,peer),attr(13,peer+b'\0'*11),attr(15,peer+ssid)):
            self.assertTrue(matches_go(ie(cap+a),peer,ssid))
    def test_requires_go(self):
        self.assertFalse(matches_go(ie(attr(3,peer)),peer,ssid))
        self.assertFalse(matches_go(ie(attr(2,b'\0\0')+attr(3,peer)),peer,ssid))
    def test_identity_conflict(self):
        self.assertFalse(matches_go(ie(cap+attr(3,peer)+attr(15,other+ssid)),peer,ssid))
        self.assertFalse(matches_go(ie(cap+attr(15,peer+b'other')),peer,ssid))
    def test_malformed(self):
        self.assertFalse(matches_go(ie(cap+attr(3,peer))[:-1],peer,ssid))
        self.assertFalse(matches_go(ie(cap+attr(3,peer)*2),peer,ssid))
    def test_fragmented(self):
        x=cap+attr(15,peer+ssid)
        self.assertTrue(matches_go(ie(x[:7])+ie(x[7:]),peer,ssid))
