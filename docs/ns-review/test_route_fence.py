import unittest
from owned_p2p import RouteFence,Refused

class Tests(unittest.TestCase):
    def setUp(self):
        self.rules=[{'priority':0,'table':'local'},{'priority':32766,'table':'main'}]
        self.routes=[]
        self.lookup=[{'dst':'192.168.5.1','from':'192.168.5.2','dev':'fixture','table':31901}]
        def q(*args):
            if args[0]=='rule':return self.rules
            if args[1]=='show':return self.routes
            return self.lookup
        self.q=q
    def fence(self):return RouteFence('fixture',_query=self.q)
    def active(self):
        f=self.fence()
        self.rules=[*self.rules,{'priority':30000,'oif':'fixture','table':31901}]
        self.routes=[{'dst':'192.168.5.0/24','dev':'fixture','table':31901}]
        return f
    def test_lifecycle(self):
        f=self.active()
        self.assertTrue(f.active('192.168.5.1','192.168.5.2'))
        self.assertFalse(f.restored())
        self.rules.pop();self.routes=[]
        self.assertTrue(f.restored())
    def test_conflict(self):
        self.rules.append({'priority':30000,'table':100})
        with self.assertRaises(Refused):self.fence()
    def test_wrong_route(self):
        f=self.active()
        self.lookup[0]['table']='main'
        self.assertFalse(f.active('192.168.5.1','192.168.5.2'))
    def test_default(self):
        f=self.active()
        self.routes.append({'dst':'default','dev':'fixture','table':31901})
        self.assertFalse(f.active('192.168.5.1','192.168.5.2'))
    def test_foreign_change(self):
        f=self.active()
        self.rules.append({'priority':1,'table':100})
        self.assertFalse(f.active('192.168.5.1','192.168.5.2'))

    def test_not_or_unexpected_selector_rejected(self):
        for addition in ({"not":True},{"src":"192.0.2.1"},{"fwmark":"0x123"}):
            f=self.active()
            self.rules[-1].update(addition)
            self.assertFalse(f.active('192.168.5.1','192.168.5.2'))
            self.rules.pop();self.routes=[]
