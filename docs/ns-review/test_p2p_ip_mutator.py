import unittest
from test_p2p_scoped_ip import raw
from p2p_scoped_ip import ScopedIp,decode
from p2p_ip_mutator import ExactIp

class Fake:
    def __init__(self,p):
        self.p=p;self.rules=[{'priority':0,'table':255}];self.routes=[];self.address=[]
        self.r6=[];self.calls=[]
    def q(self,*a):
        if a[:2]==('-4','rule'):return self.rules
        if a[:3]==('-4','route','show'):return self.routes
        if a[:2]==('-4','address'): return [{'ifname':'fixture','ifindex':5,'addr_info':self.address}]
        if a[0]=='-6':return self.r6
        if a[:3]==('-4','route','get'):return [{'table':31901,'dev':'fixture','dst':self.p.lease.host,'from':self.p.lease.local}]
        raise AssertionError()
    def act(self,a):
        self.calls.append(a)
        rule={'priority':30000,'oif':'fixture','dst':'192.168.49.1','table':31901}
        route={'dst':'192.168.49.1','dev':'fixture','prefsrc':'192.168.49.2','table':31901,'scope':'link'}
        local={'dst':'192.168.49.2','dev':'fixture','table':255,'scope':'host','type':'local'}
        ip={'family':'inet','local':'192.168.49.2','prefixlen':32}
        if a==self.p.addr:self.address=[ip];self.routes.append(local)
        elif a==self.p.route:self.routes.append(route)
        elif a==self.p.rule:self.rules.append(rule)
        elif a==self.p.delete(self.p.addr):self.address=[];self.routes.remove(local)
        elif a==self.p.delete(self.p.route):self.routes.remove(route)
        elif a==self.p.delete(self.p.rule):self.rules.remove(rule)
        else:raise AssertionError()
        return True

class Tests(unittest.TestCase):
    def fixture(self):
        p=ScopedIp('fixture',5,decode(raw(),allow_gateway_candidate=True));f=Fake(p)
        x=ExactIp(p,armed=True,owner_guard=lambda:True,cleanup_registered=lambda _:True,
                  _q=f.q,_act=f.act,_idx=lambda _:5,_dns=lambda:b'fixture')
        return p,f,x
    def test_roundtrip(self):
        p,f,x=self.fixture()
        with p.activate(armed=True,owner_guard=lambda:True,preflight=x.preflight,mutate=x.mutate,
            verify=x.verify,cleaned=x.cleaned,watchdog=lambda *_:True) as guard:
            self.assertTrue(guard())
        self.assertTrue(x.cleaned(p))
    def test_other_rule(self):
        p,f,x=self.fixture()
        self.assertFalse(x.mutate(('route','add','default','dev','fixture')))
        self.assertEqual(f.calls,[])
    def test_ipv6_deviation(self):
        p,f,x=self.fixture()
        f.r6.append({'dst':'default','dev':'fixture'})
        self.assertFalse(x.preflight(p))
        self.assertFalse(x.mutate(p.addr))
    def test_failure_exact_cleanup(self):
        p,f,x=self.fixture(); orig=x.act
        def fail(a):
            if a==p.rule:return False
            return orig(a)
        x.act=fail
        with self.assertRaises(Exception),p.activate(armed=True,owner_guard=lambda:True,preflight=x.preflight,
            mutate=x.mutate,verify=x.verify,cleaned=x.cleaned,watchdog=lambda *_:True):pass
        self.assertTrue(x.cleaned(p))
