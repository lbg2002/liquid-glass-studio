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
    def test_runtime_failure_preserves_legacy(self):
        from unittest.mock import patch
        import subprocess
        managed,legacy=self.m.runtime_paths()
        self.put(legacy/'bin/python',b'legacy')
        with patch('liquid_island.integrations.subprocess.run',side_effect=subprocess.CalledProcessError(1,['python'])):
            with self.assertRaises(PolicyError):self.m.install_runtime()
        self.assertFalse(managed.exists())
        self.assertEqual((legacy/'bin/python').read_bytes(),b'legacy')
    def test_runtime_success_and_idempotence(self):
        from unittest.mock import patch
        managed,legacy=self.m.runtime_paths()
        def fake_run(args,**kwargs):
            if 'venv' in args:self.put(managed/'bin/python',b'fake')
        with patch('liquid_island.integrations.subprocess.run',side_effect=fake_run) as run:
            self.assertTrue(self.m.install_runtime()['changed'])
            self.assertFalse(self.m.install_runtime()['changed'])
            self.assertEqual(run.call_count,3)
        self.assertTrue(self.m.runtime_status()['managedReady'])
        self.assertEqual(self.m.entry('codex')['command'],str(managed/'bin/python'))
    def test_zcode_disabled(self):
        skill,config,_=self.m.paths('zcode')
        self.put(config,b'{"features":{"mcp":false}}')
        with self.assertRaises(PolicyError):self.m.apply('zcode')
        self.assertFalse(skill.exists())
    def test_lite_switch(self):
        for host in ('codex','zcode','dsh'):
            self.m.apply(host)
            self.m.apply(host,mode='lite')
            self.assertEqual(self.m.plan(host)['mode'],'lite')
            self.assertFalse(self.m.apply(host)['changed'])
            self.m.apply(host,mode='standard')
            self.assertEqual(self.m.plan(host)['mode'],'standard')
            self.m.apply(host,remove=True)
    def test_probe_refuses_changed_config(self):
        from unittest.mock import patch
        self.m.apply('codex',mode='lite')
        self.store.grant('codex',['display'])
        _,config,_=self.m.paths('codex')
        self.put(config,config.read_bytes().replace(b'serve-lite',b'serve'))
        with patch('liquid_island.lite_probe.probe') as probe:
            with self.assertRaises(PolicyError):self.m.probe('codex')
            probe.assert_not_called()
    def test_hook_install(self):
        from liquid_island.hook_install import HookInstall
        h=HookInstall(self.m)
        for host in ('codex','zcode'):
            path,manifest=h.paths(host)
            self.put(path,b'{"other":1}')
            self.assertTrue(h.apply(host)['changed'])
            self.assertTrue(h.status(host)['enabled'])
            self.assertFalse(h.apply(host)['changed'])
            data=json.loads(path.read_bytes());data['extra']=2;self.put(path,json.dumps(data).encode())
            self.assertTrue(h.apply(host,remove=True)['changed'])
            self.assertEqual(json.loads(path.read_bytes()),{'other':1,'extra':2})
            self.assertFalse(manifest.exists())
    def test_hook_renew_toggle(self):
        from liquid_island.hook_install import HookInstall
        h=HookInstall(self.m);path,_=h.paths('codex')
        h.apply('codex',renew=True)
        self.assertIn('PostToolUse',json.loads(path.read_bytes())['hooks'])
        self.assertFalse(h.apply('codex')['changed'])
        h.apply('codex',renew=False)
        self.assertNotIn('PostToolUse',json.loads(path.read_bytes())['hooks'])
        h.apply('codex',remove=True)
        self.assertFalse(path.exists())
    def test_hook_conflict(self):
        from liquid_island.hook_install import HookInstall
        h=HookInstall(self.m)
        path,_=h.paths('zcode')
        self.put(path,b'{"hooks":{"enabled":false}}')
        with self.assertRaises(PolicyError):h.apply('zcode')
        self.assertEqual(path.read_bytes(),b'{"hooks":{"enabled":false}}')
        path,_=h.paths('codex');h.apply('codex')
        x=json.loads(path.read_bytes());x['hooks']['Stop'][0]['hooks'][0]['timeout']=9
        self.put(path,json.dumps(x).encode())
        with self.assertRaises(PolicyError):h.apply('codex',remove=True)
    def test_long_grant(self):
        g=self.store.grant('codex',['display'],hours=0)
        self.assertTrue(g['active']);self.assertEqual(g['expiresAt'],0)
        self.store.authorize('codex')
        self.store.revoke('codex')
        with self.assertRaises(PolicyError):self.store.authorize('codex')
if __name__=='__main__':unittest.main()
