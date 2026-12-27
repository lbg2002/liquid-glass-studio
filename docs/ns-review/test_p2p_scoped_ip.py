import unittest,struct,ipaddress
from p2p_scoped_ip import decode,ScopedIp,Blocked
from dhcp_lease_hook import encode
def raw(ip='192.168.49.2',mask='255.255.255.0',gw='192.168.49.1',server='192.168.49.1',lease=120):
    return struct.pack('!4s4s4s4sI',*(ipaddress.IPv4Address(x).packed for x in (ip,mask,gw,server)),lease)
class Tests(unittest.TestCase):
    def test_hook_fields_only(self):
        env=dict(NS01_DHCP_IFACE='fixture',NS01_DHCP_INDEX='5',interface='fixture',ip='192.168.49.2',
                 subnet='255.255.255.0',router='192.168.49.1',serverid='192.168.49.1',lease='120',
                 dns='malicious ignored',hostname='ignored')
        self.assertEqual(encode(env,'bound',lambda _:5),raw())
        self.assertIsNone(encode(env,'deconfig',lambda _:5))
        self.assertIsNone(encode(env,'bound',lambda _:4))
        self.assertIsNone(encode(dict(env,router='192.168.49.1 192.168.49.3'),'bound',lambda _:5))
    def test_candidate(self):
        with self.assertRaises(Blocked):decode(raw())
        l=decode(raw(),allow_gateway_candidate=True)
        self.assertEqual(l.host,'192.168.49.1')
        with self.assertRaises(Blocked):decode(raw(),expected_host='192.168.49.3')
    def test_bad_leases(self):
        for pkt in (raw(mask='255.0.255.0'),raw(gw='8.8.8.8'),raw(server='192.168.49.3'),
                    raw(gw='192.168.49.2'),raw(lease=10)):
            with self.subTest(),self.assertRaises(Blocked):decode(pkt,allow_gateway_candidate=True)
    def fixture(self):
        return ScopedIp('fixture',5,decode(raw(),allow_gateway_candidate=True))
    def test_exact_transaction(self):
        p=self.fixture();calls=[]
        with p.activate(armed=True,owner_guard=lambda:True,preflight=lambda _:True,
              mutate=lambda argv:calls.append(argv) or True,verify=lambda _:True,
              cleaned=lambda _:True,watchdog=lambda *_:True) as guard:
            self.assertTrue(guard())
            self.assertEqual(calls,[p.addr,p.route,p.rule])
            self.assertNotIn('default',' '.join(sum(calls,())))
        self.assertEqual(calls[3:],[p.delete(p.rule),p.delete(p.route),p.delete(p.addr)])
    def test_watchdog_required(self):
        p=self.fixture()
        with self.assertRaises(Blocked),p.activate(armed=True,owner_guard=lambda:True,
             preflight=lambda _:True,mutate=lambda _:self.fail(),verify=lambda _:True,
             cleaned=lambda _:True,watchdog=lambda *_:False):pass
    def test_failure_cleanup(self):
        p=self.fixture();calls=[]
        def mutate(x):
            calls.append(x);return x!=p.route
        with self.assertRaises(Blocked),p.activate(armed=True,owner_guard=lambda:True,
             preflight=lambda _:True,mutate=mutate,verify=lambda _:True,cleaned=lambda _:True,
             watchdog=lambda *_:True):pass
        self.assertEqual(calls,[p.addr,p.route,p.delete(p.route),p.delete(p.addr)])
