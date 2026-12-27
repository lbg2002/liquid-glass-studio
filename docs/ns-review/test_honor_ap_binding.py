"""Synthetic only: actual radio/SSID/credentials never accessed."""
import unittest
from owned_p2p import find_honor_binding,Refused

PEER="02:00:00:00:00:11"
BSSID="02:00:00:00:00:22"
SSID=b"DIRECT-fixture"

class Fake:
    class G:
        @staticmethod
        def Variant(sig,value):return sig,value
    def __init__(self,aps=None,after=None,fail=False):
        self.aps=aps or {};self.after=after;self.fail=fail;self.calls=[];self.lastscan=1
    def prop(self,obj,iface,k):
        if obj=="dev":
            return {"Interface":"fixture","AccessPoints":list(self.aps),"LastScan":self.lastscan}[k]
        return self.aps[obj][k]
    def call(self,*args):
        self.calls.append(args)
        if self.fail:raise RuntimeError("private data forbidden")
        if self.after is not None:self.aps=self.after
        self.lastscan+=1

def ap(mac=BSSID,seen=100,freq=5180,rsn=0x100,ssid=SSID):
    return {"HwAddress":mac,"Ssid":ssid,"LastSeen":seen,"Frequency":freq,"RsnFlags":rsn}

class Cases(unittest.TestCase):
    def get(self,b,*,proof="Unavailable",allow=False,scan=True):
        return find_honor_binding(b,"dev",SSID,PEER,5180,allow_active_scan=scan,
             allow_ssid_psk_candidate=allow,topology_guard=lambda:True,_boot=lambda:100.5,_phy=lambda *_:True,
             _p2p_identity=lambda *_:proof)
    def test_direct_exact(self):
        b=Fake({"a":ap(PEER)})
        r=self.get(b);self.assertEqual((r.method,r.bssid),("ExactBssid",PEER));self.assertEqual(b.calls,[])
    def test_p2p_group_owner_mapping_only(self):
        b=Fake({"a":ap()})
        r=self.get(b,proof="Match");self.assertEqual((r.method,r.bssid),("P2pGoIdentity",BSSID));self.assertEqual(b.calls,[])
    def test_explicit_psk_candidate_after_scan_only(self):
        b=Fake({"a":ap()},after={"a":ap()})
        r=self.get(b,allow=True);self.assertEqual((r.method,r.bssid),("SessionPskCandidate",BSSID))
        self.assertEqual(len(b.calls),1)
        self.assertEqual(b.calls[0][-1],("(a{sv})",({"ssids":("aay",[SSID])},)))
        b=Fake({"a":ap()},after={"a":ap()})
        with self.assertRaises(Refused) as e:self.get(b,allow=False)
        self.assertEqual(e.exception.code,"ApDeviceIdentityUnverified")
        self.assertEqual(len(b.calls),1)
    def test_explicit_identity_conflict_never_falls_back(self):
        b=Fake({"a":ap()})
        with self.assertRaises(Refused) as e:self.get(b,allow=True,proof="Conflict")
        self.assertEqual(e.exception.code,"ApP2pIdentityConflict");self.assertEqual(b.calls,[])
    def test_no_multiple_or_invalid_rsn_frequency_candidates(self):
        for rows,code in [
            ({"a":ap(),"b":ap("02:00:00:00:00:33")},"ApDuplicateSsid"),
            ({"a":ap(freq=2412)},"ApFrequencyMismatch"),
            ({"a":ap(rsn=0)},"ApRsnPskMissing"),
            ({"a":ap(PEER,ssid=b"other")},"ApSsidMismatch")]:
            b=Fake(rows)
            with self.assertRaises(Refused) as e:self.get(b,allow=True)
            self.assertEqual(e.exception.code,code)
            self.assertEqual(b.calls,[])
    def test_stale_candidate_or_absence_after_scan_rejected(self):
        for rows,code in [
            ({"a":ap(seen=90)},"ApStale"),
            ({},"ApNotFoundAfterScan")]:
            b=Fake({},after=rows)
            with self.assertRaises(Refused) as e:self.get(b,allow=True)
            self.assertEqual(e.exception.code,code);self.assertEqual(len(b.calls),1)
    def test_scan_error_is_fixed_and_not_private(self):
        b=Fake({},fail=True)
        with self.assertRaises(Refused) as e:self.get(b,allow=True)
        self.assertEqual(str(e.exception),"ScanRequestFailed")
        self.assertEqual(len(b.calls),1)
