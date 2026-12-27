import unittest,tempfile,os,pathlib
from helper_cleanup import write_plan,read_plan,cleanup_owned,Blocked
from test_p2p_ip_mutator import Fake
from test_p2p_scoped_ip import raw
from p2p_scoped_ip import ScopedIp,decode
class Tests(unittest.TestCase):
    def plan(self):
        return ScopedIp('fixture',5,decode(raw(),allow_gateway_candidate=True))
    def test_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d); r=p/('liquidsend-p2p-'+'0'*32);r.mkdir(mode=0o700)
            plan=self.plan()
            self.assertTrue(write_plan(r,plan,_uid=os.getuid(),_run_root=p))
            read=read_plan(r,_uid=os.getuid(),_run_root=p)
            self.assertEqual(read.addr,plan.addr)
            with self.assertRaises(FileExistsError):write_plan(r,plan,_uid=os.getuid(),_run_root=p)
    def test_kill_recovery(self):
        p=self.plan();f=Fake(p)
        for k in (p.addr,p.route,p.rule):f.act(k)
        self.assertTrue(cleanup_owned(p,armed=True,watchdog_ownership=lambda _:True,link_owned=lambda _:True,
                    _q=f.q,_act=f.act,_idx=lambda _:5))
        self.assertEqual(f.calls[-3:],[p.delete(p.rule),p.delete(p.route),p.delete(p.addr)])
    def test_interface_reused(self):
        p=self.plan();f=Fake(p)
        f.act(p.rule);f.calls.clear()
        self.assertFalse(cleanup_owned(p,armed=True,watchdog_ownership=lambda _:True,link_owned=lambda _:True,
                    _q=f.q,_act=f.act,_idx=lambda _:6))
        self.assertEqual(f.calls,[])
    def test_rule_conflict(self):
        p=self.plan();f=Fake(p)
        f.rules.append({'priority':30000,'table':999})
        self.assertFalse(cleanup_owned(p,armed=True,watchdog_ownership=lambda _:True,link_owned=lambda _:True,
                    _q=f.q,_act=f.act,_idx=lambda _:5))
        self.assertEqual(f.calls,[])
    def test_gone_link_stale_rule(self):
        p=self.plan();f=Fake(p);f.act(p.rule)
        def absent(_):raise OSError()
        self.assertTrue(cleanup_owned(p,armed=True,watchdog_ownership=lambda _:True,link_owned=lambda _:False,
                    _q=f.q,_act=f.act,_idx=absent))
