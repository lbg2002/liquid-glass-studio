import unittest
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from owned_p2p import find_ap,phy_supports,Refused

class Tests(unittest.TestCase):
    class Fake:
        class G:
            @staticmethod
            def Variant(sig,x):return (sig,x)
        def __init__(self,visible=False,freq=5180,rsn=0x100):self.visible=visible;self.freq=freq;self.rsn=rsn;self.calls=[]
        def prop(self,p,i,k):
            return {'Interface':'fixture','LastScan':int(self.visible),
                    'HwAddress':'02:00:00:00:00:01','Ssid':b'fixture',
                    'Frequency':self.freq,'RsnFlags':self.rsn,'AccessPoints':['ap'] if self.visible else []}[k]
        def call(self,*args):self.calls.append(args);self.visible=True
    def lookup(self,b,allow=False):
        return find_ap(b,'dev',b'fixture','02:00:00:00:00:01',5180,
            allow_active_scan=allow,topology_guard=lambda:True,_phy=lambda *x:True)
    def test_cache(self):
        b=self.Fake(True);self.assertEqual(self.lookup(b),'ap');self.assertEqual(b.calls,[])
    def test_disarmed(self):
        b=self.Fake()
        with self.assertRaises(Refused):self.lookup(b)
        self.assertEqual(b.calls,[])
    def test_directed(self):
        b=self.Fake();self.assertEqual(self.lookup(b,True),'ap')
        self.assertEqual(len(b.calls),1)
        self.assertEqual(b.calls[0][-1],('(a{sv})',({'ssids':('aay',[b'fixture'])},)))
    def test_known_bssid_mismatch(self):
        for b in (self.Fake(True,2412),self.Fake(True,rsn=0)):
            with self.assertRaises(Refused):self.lookup(b,True)
            self.assertEqual(b.calls,[])
    def test_phy(self):
        with TemporaryDirectory() as d:
            base=Path(d);(base/'fixture').mkdir();(base/'phy0').mkdir();(base/'fixture'/'phy80211').symlink_to(base/'phy0')
            for line,ok in (('* 5180 MHz [36] (no IR)',True),('* 5180 MHz [36] (disabled)',False),('* 2412 MHz [1]',False)):
                self.assertEqual(phy_supports('fixture',5180,_sys=base,_run=lambda *a,**kw:SimpleNamespace(stdout=line)),ok)

    def test_denied_scan_and_timeout_never_repeat(self):
        class Denied(self.Fake):
            def call(self,*args):
                self.calls.append(args)
                raise RuntimeError("synthetic denial")
        denied=Denied()
        with self.assertRaises(Refused):self.lookup(denied,True)
        self.assertEqual(len(denied.calls),1)
        class Stale(self.Fake):
            def call(self,*args):self.calls.append(args)
        stale=Stale()
        times=iter([0,0,3,7,8])
        with self.assertRaises(Refused):
            find_ap(stale,'dev',b'fixture','02:00:00:00:00:01',5180,
                    allow_active_scan=True,topology_guard=lambda:True,_phy=lambda *x:True,
                    _clock=lambda:next(times),_sleep=lambda _:None)
        self.assertEqual(len(stale.calls),1)

    def test_zero_only_explicit_unique_actual_ap_frequency(self):
        b=self.Fake(True,freq=5180);calls=[]
        phy=lambda iface,freq: calls.append(freq) or freq==5180
        with self.assertRaises(Refused):
            find_ap(b,'dev',b'fixture','02:00:00:00:00:01',0,topology_guard=lambda:True,_phy=phy)
        self.assertEqual(find_ap(b,'dev',b'fixture','02:00:00:00:00:01',0,
                         allow_unspecified_frequency=True,topology_guard=lambda:True,_phy=phy),'ap')
        self.assertEqual(calls,[5180])
        for bad in (0,5185,5955):
            b=self.Fake(True,freq=bad)
            with self.assertRaises(Refused):
                find_ap(b,'dev',b'fixture','02:00:00:00:00:01',0,
                        allow_unspecified_frequency=True,topology_guard=lambda:True,_phy=phy)
