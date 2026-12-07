import json,os,sys,tempfile,unittest,tomllib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island.policy import GrantStore,PolicyError
from liquid_island.integrations import Integrations,SERVER
class TestIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name);self.store=GrantStore(self.home/'grants')
        self.m=Integrations(self.home,self.store)
    def put(self,p,b):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
    def test_codex(self):
        skill,config,_=self.m.paths('codex')
        original=b'model = "test"\n[mcp_servers.other]\ncommand = "other"\n'
        self.put(config,original)
        self.assertTrue(self.m.apply('codex')['changed'])
        self.assertFalse(self.m.apply('codex')['changed'])
        with config.open('ab') as f:f.write(b'\n[other]\nvalue = 1\n')
        self.m.apply('codex',remove=True)
        self.assertEqual(config.read_bytes(),original+b'\n[other]\nvalue = 1\n')
        self.assertFalse(skill.exists())
    def test_zcode(self):
        skill,config,_=self.m.paths('zcode')
        original={'model':'test','mcp':{'servers':{'other':{'command':'other'}}}}
        self.put(config,json.dumps(original).encode())
        self.m.apply('zcode')
        self.assertEqual(json.loads(config.read_bytes())['mcp']['servers'][SERVER]['type'],'stdio')
        self.assertFalse(self.m.apply('zcode')['changed'])
        x=json.loads(config.read_bytes());x['new']='keep';self.put(config,json.dumps(x).encode())
        self.m.apply('zcode',remove=True)
        self.assertEqual(json.loads(config.read_bytes()),dict(original,new='keep'))
    def test_conflict_and_shared(self):
        skill,config,_=self.m.paths('zcode')
        self.put(self.home/'.agents/mcp.json',b'{"mcpServers":{"other":{"command":"x"}}}')
        with self.assertRaises(PolicyError):self.m.apply('zcode')
        self.assertFalse(skill.exists())
        self.assertFalse(config.exists())
        self.put(skill,b'user-owned')
        with self.assertRaises(PolicyError):self.m.apply('zcode')
        self.assertEqual(skill.read_bytes(),b'user-owned')
    def test_dsh(self):
        skill,config,_=self.m.paths('dsh')
        self.assertEqual(self.m.apply('dsh')['mcpMode'],'manual-profile-snippet')
        self.assertIn(b'toolLoading: on-demand',config.read_bytes())
        self.m.apply('dsh',remove=True);self.assertFalse(config.exists())
    def test_plan_no_writes(self):
        skill,config,manifest=self.m.paths('codex')
        self.m.plan('codex')
        self.assertFalse(skill.exists() or config.exists() or manifest.exists())
    def test_runtime_plan_and_existing(self):
        managed,legacy=self.m.runtime_paths()
        self.assertTrue(self.m.runtime_status()['installAllowed'])
        managed.mkdir(parents=True)
        self.assertFalse(self.m.runtime_status()['installAllowed'])
        with self.assertRaises(PolicyError):self.m.install_runtime()
        self.assertTrue(managed.exists())
    def test_zcode_disabled(self):
        skill,config,_=self.m.paths('zcode')
        self.put(config,b'{"features":{"mcp":false}}')
        with self.assertRaises(PolicyError):self.m.apply('zcode')
        self.assertFalse(skill.exists())
    def test_long_grant(self):
        g=self.store.grant('codex',['display'],hours=0)
        self.assertTrue(g['active']);self.assertEqual(g['expiresAt'],0)
        self.store.authorize('codex')
        self.store.revoke('codex')
        with self.assertRaises(PolicyError):self.store.authorize('codex')
if __name__=='__main__':unittest.main()
