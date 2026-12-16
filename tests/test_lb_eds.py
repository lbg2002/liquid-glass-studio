import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from calendar_integration import selected_sources,valid_uid
class Sources(unittest.TestCase):
    def test_exact(self):
        rows=[{"uid":"source","name":"same"},{"uid":"source2","name":"same"}]
        self.assertEqual(selected_sources(rows,["source"]),["source"])
        with self.assertRaises(ValueError):selected_sources(rows,["unknown"])
        self.assertFalse(valid_uid("source\nother"))
        self.assertEqual(selected_sources(rows,[]),[])
if __name__=="__main__":unittest.main()
