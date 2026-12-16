import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island import GrantStore,PolicyError
from liquid_island.approval import ApprovalIntent,ApprovalRelay
from test_agent_sdk import Transport
class Replies(Transport):
    def __init__(self):super().__init__();self.reply={"ok":True,"status":"pending"}
    def call(self,args,token=None,timeout=8):
        if args[0]=="watch":
            if self.after:self.after()
            return self.reply
        return super().call(args,token,timeout)
class TestRelay(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.now=0
        self.store=GrantStore(Path(self.temp.name)/"grants")
        self.store.grant("intentos",["interact"])
        self.t=Replies()
        self.intent=ApprovalIntent("request-1",1,"a"*64,"确认操作","由 Broker 核对操作范围")
    def relay(self):
        x=ApprovalRelay(store=self.store,transport=self.t,clock=lambda:self.now);self.addCleanup(x.close);return x
    def test_one_shot(self):
        r=self.relay();r.start(self.intent)
        self.assertFalse(r.poll(self.intent)["approved"])
        self.t.reply={"ok":True,"status":"answered","type":"action","action":"approve"}
        self.assertTrue(r.poll(self.intent)["approved"])
        self.assertFalse(r.poll(self.intent)["approved"])
        with self.assertRaises(RuntimeError):r.start(self.intent)
    def test_concurrent_consumers(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        r=self.relay();r.start(self.intent)
        self.t.reply={"ok":True,"status":"answered","type":"action","action":"approve"}
        barrier=Barrier(2)
        def consume():
            barrier.wait(timeout=2)
            return r.poll(self.intent)["approved"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            a,b=[pool.submit(consume) for _ in range(2)]
            self.assertEqual(sum([a.result(timeout=3),b.result(timeout=3)]),1)
    def test_close_during_poll_discards_late_approval(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        entered=Event();release=Event();budgets=[]
        original=self.t.call
        def call(args,token=None,timeout=8):
            if args[0]=="watch":
                budgets.append(timeout);entered.set()
                if not release.wait(3):raise AssertionError("fixture timed out")
                return {"ok":True,"status":"answered","type":"action","action":"approve"}
            return original(args,token,timeout)
        self.t.call=call
        r=self.relay();r.start(self.intent)
        with ThreadPoolExecutor(max_workers=2) as pool:
            poll=pool.submit(r.poll,self.intent,5)
            try:
                self.assertTrue(entered.wait(1))
                close=pool.submit(r.close);close.result(timeout=1)
            finally:release.set()
            self.assertFalse(poll.result(timeout=2)["approved"])
        self.assertEqual(budgets,[5])
    def test_stale_request_invalidates_inflight_poll(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        entered=Event();release=Event()
        original=self.t.call
        def call(args,token=None,timeout=8):
            if args[0]=="watch":
                entered.set()
                if not release.wait(3):raise AssertionError("fixture timed out")
                return {"ok":True,"status":"answered","type":"action","action":"approve"}
            return original(args,token,timeout)
        self.t.call=call
        r=self.relay();r.start(self.intent)
        with ThreadPoolExecutor(max_workers=2) as pool:
            poll=pool.submit(r.poll,self.intent,3)
            try:
                self.assertTrue(entered.wait(1))
                stale=ApprovalIntent("request-1",2,"a"*64,"确认操作","由 Broker 核对操作范围")
                self.assertEqual(pool.submit(r.poll,stale).result(timeout=1)["status"],"stale")
            finally:release.set()
            self.assertFalse(poll.result(timeout=2)["approved"])
    def test_other_response_never_approved(self):
        for reply in [{"ok":True,"status":"denied","type":"action","action":"deny"},{"ok":True,"status":"answered","type":"reply","text":"approve"},{"ok":True,"status":"answered","type":"action","action":"confirm"},{"ok":True,"status":"dismissed"},{"ok":False,"status":"answered","type":"action","action":"approve"}]:
            r=self.relay();r.start(self.intent);self.t.reply=reply
            self.assertFalse(r.poll(self.intent)["approved"]);self.assertTrue(r.closed)
    def test_stale_timeout_and_revoke(self):
        r=self.relay();r.start(self.intent)
        self.assertEqual(r.poll(ApprovalIntent("request-1",2,"a"*64,"确认操作","由 Broker 核对操作范围"))["status"],"stale")
        r=self.relay();r.start(self.intent,ttl=1);self.now=1
        self.assertEqual(r.poll(self.intent)["status"],"timed_out")
        r=self.relay();r.start(self.intent)
        self.t.reply={"ok":True,"status":"answered","type":"action","action":"approve"}
        self.t.after=lambda:self.store.revoke("intentos")
        self.assertFalse(r.poll(self.intent)["approved"])
    def test_no_default_grant_or_truncation(self):
        self.store.revoke("intentos")
        with self.assertRaises(PolicyError):self.relay()
        with self.assertRaises(ValueError):ApprovalIntent("r",1,"a"*64,"x","x"*201)
if __name__=="__main__":unittest.main()
