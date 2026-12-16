import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island import TaskBridge,GrantStore,IslandError
from test_agent_sdk import Transport
class Tasks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.now=0
        self.store=GrantStore(Path(self.tmp.name)/"grants",clock=lambda:100)
        self.store.grant("research",["display"])
        self.transport=Transport()
    def bridge(self,**kw):
        return TaskBridge("research",store=self.store,transport=self.transport,clock=lambda:self.now,**kw)
    def test_coalesced_callbacks(self):
        with self.bridge() as bridge:
            with bridge.task("train",1000) as t:
                for i in range(1,1001):
                    self.now=i/100
                    t.update(i)
                self.assertLessEqual(len(self.transport.calls),6)
                self.now+=1
            self.assertEqual(t.state,"ended")
            self.assertEqual(self.transport.calls[-1][0][:2],["activity","finish"])
    def test_failure_no_false_completion(self):
        with self.assertRaises(ValueError):
            with self.bridge() as bridge:
                with bridge.task("build") as t:
                    self.now=1
                    t.update(1)
                    raise ValueError("application failure")
        self.assertFalse(any(a[:2]==["activity","finish"] for a,_ in self.transport.calls))
        self.assertTrue(any(a[:2]==["activity","clear"] for a,_ in self.transport.calls))
    def test_missing_grant_does_not_break_work(self):
        self.store.revoke("research")
        with self.bridge() as bridge:
            with bridge.task("offline") as t:
                self.assertEqual(t.state,"detached")
                self.assertFalse(t.update(1))
        self.assertEqual(self.transport.calls,[])
    def test_invalid_progress_and_independence(self):
        with self.bridge() as a,self.bridge() as b:
            t=a.task("a",10).start();u=b.task("b",None).start()
            self.assertNotEqual(t.handle,u.handle)
            with self.assertRaises(ValueError):t.update(11)
            self.now=2
            self.assertTrue(u.update(7))
            self.assertNotIn("--progress",self.transport.calls[-1][0])
            self.store.revoke("research")
            self.now=4
            self.assertFalse(u.update(8))
            self.assertEqual(u.state,"detached")
if __name__=="__main__":unittest.main()
