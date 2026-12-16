import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/"regression"))
from lb_metrics import parse_stat,parse_memory,summarize,safe_counters
import tempfile
import json

class MetricsTests(unittest.TestCase):
    def test_stat_units_and_comm(self):
        fields=["S","2"]+["0"]*18
        fields[11]="12";fields[12]="8";fields[19]="123"
        self.assertEqual(parse_stat("77 (name ) odd) "+" ".join(fields)),
                         {"pid":77,"ppid":2,"ticks":20,"start":123})
        self.assertEqual(parse_memory("Rss: 20 kB\nPss: 5 kB\n"),{"rss":20480,"pss":5120})
    def test_cpu_and_pss(self):
        a={"pid":1,"start":1,"ticks":10,"pss":100,"rss":200}
        b={"pid":2,"start":2,"ticks":30,"pss":300,"rss":400}
        out=summarize({"shell":[a,b]},{"shell":[dict(a,ticks=20),dict(b,ticks=50)]},2,100)["shell"]
        self.assertAlmostEqual(out["cpu_percent_single_core"],15)
        self.assertEqual(out["pss_bytes"],400)
        self.assertFalse(out["process_churn_or_missing"])
    def test_reuse_missing_and_churn(self):
        a={"pid":1,"start":1,"ticks":10,"pss":100,"rss":200}
        b=dict(a,start=2,ticks=100,pss=None)
        out=summarize({"browser":[a]},{"browser":[b]},1,100)["browser"]
        self.assertIsNone(out["cpu_percent_single_core"])
        self.assertIsNone(out["pss_bytes"])
        self.assertTrue(out["process_churn_or_missing"])
        self.assertIsNone(summarize({"hub":[]},{"hub":[]},1,100)["hub"]["cpu_percent_single_core"])
    def test_counters_reject_private_data(self):
        self.assertIsNone(safe_counters(None)["sources"])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"c.json"
            p.write_text(json.dumps({"sources":2}))
            self.assertEqual(safe_counters(p)["sources"],2)
            p.write_text(json.dumps({"title":"private"}))
            with self.assertRaises(ValueError):safe_counters(p)

if __name__=="__main__":unittest.main()
