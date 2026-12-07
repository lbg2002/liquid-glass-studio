import os,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island import AgentSession,GrantStore,PolicyError,IslandError
class Transport:
    def __init__(self):self.calls=[];self.after=None
    def call(self,args,token=None,timeout=8):
        self.calls.append((args,token))
        if self.after:self.after()
        if args[0] in ('notify','ask') or args[:2]==['activity','create']:
            return {'ok':True,'id':'test:id','token':'a'*64,'expiresAtMs':123}
        if args[0]=='watch':return {'ok':True,'status':'answered','text':'reply','token':'never expose','id':'test:id'}
        return {'ok':True}
    def card(self,payload,token=None):
        self.calls.append((payload,token))
        return {'ok':True,'id':payload['id'],'token':'a'*64}
class TestSDK(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.wall=100;self.tick=0
        self.store=GrantStore(Path(self.tmp.name)/'grants',clock=lambda:self.wall)
        self.t=Transport()
    def session(self,*scopes):
        self.store.grant('test',scopes)
        return AgentSession('test',self.store,self.t,clock=lambda:self.tick)
    def test_default_deny(self):
        with self.assertRaises(PolicyError):AgentSession('test',self.store,self.t)
        s=self.session('display')
        with self.assertRaises(PolicyError):s.weather()
        with self.assertRaises(PolicyError):s.config_set('island-idle-style','weather')
        self.assertFalse(self.t.calls)
    def test_grant_revoke_rotate_expire(self):
        s=self.session('weather.read')
        self.assertTrue(s.weather()['ok'])
        self.store.grant('test',['weather.read'],replace=True)
        with self.assertRaises(PolicyError):s.weather()
        s=AgentSession('test',self.store,self.t)
        self.store.revoke('test')
        with self.assertRaises(PolicyError):s.weather()
        self.store.grant('test',['weather.read'],hours=1)
        s=AgentSession('test',self.store,self.t);self.wall+=3601
        with self.assertRaises(PolicyError):s.weather()
    def test_isolation_and_reply_redaction(self):
        s=self.session('display','interact')
        a=s.ask('Choose')
        self.assertNotIn('token',a)
        self.assertNotIn('id',a)
        self.assertEqual(s.result(a['handle'])['text'],'reply')
        self.assertNotIn('token',s.result(a['handle']))
        other=AgentSession('test',self.store,self.t)
        with self.assertRaises(IslandError):other.result(a['handle'])
        self.t.after=lambda:self.store.revoke('test')
        with self.assertRaises(PolicyError):s.result(a['handle'])
    def test_config_and_card_scopes(self):
        s=self.session('display','config.write')
        with self.assertRaises(IslandError):s.config_set('island-enable-dbus-api',False)
        self.tick+=1
        s.config_set('island-idle-style','weather')
        self.assertIn('--dry-run',self.t.calls[-1][0])
        self.tick+=1
        with self.assertRaises(PolicyError):s.card('Button',[{'type':'button','id':'a','label':'A'}])
    def test_rate_limit_and_argument_boundaries(self):
        s=self.session('display')
        a=s.activity('--title=literal',.2)
        self.assertIn('--title=--title=literal',self.t.calls[-1][0])
        with self.assertRaises(IslandError):s.update(a['handle'],.5)
        self.tick+=1
        s.update(a['handle'],.5)
        self.assertEqual(self.t.calls[-1][1],'a'*64)
    def test_retained_handles_do_not_block_new_work(self):
        s=self.session('display')
        for i in range(40):
            self.tick+=2
            s.notify('short',ttl=1)
        self.assertLessEqual(len(s.handles),32)
        self.assertEqual(sum(r['activeUntil']>self.tick for r in s.handles.values()),1)
    def test_active_handle_limit(self):
        s=self.session('display')
        for i in range(8):
            self.tick+=1;s.notify('active',ttl=120)
        self.tick+=1
        with self.assertRaises(IslandError):s.notify('ninth',ttl=120)
    def test_metadata_coalescing(self):
        from liquid_island.monitor import AgentMonitor
        from unittest.mock import patch
        monitor=AgentMonitor(self.store)
        with patch('liquid_island.monitor.time.time',return_value=100):monitor.record('qa','update','ok',coalesce_seconds=5)
        with patch('liquid_island.monitor.time.time',return_value=102):monitor.record('qa','update','ok',coalesce_seconds=5)
        self.assertEqual(len(monitor.events()),1)
        with patch('liquid_island.monitor.time.time',return_value=103):monitor.record('qa','update','denied',coalesce_seconds=5)
        self.assertEqual(len(monitor.events()),2)
        with patch('liquid_island.monitor.time.time',return_value=106):monitor.record('qa','update','ok',coalesce_seconds=5)
        self.assertEqual(len(monitor.events()),3)
    def test_unknown_progress_and_close(self):
        s=self.session('display','interact')
        h=s.activity('Working')['handle']
        self.assertNotIn('--progress',self.t.calls[-1][0])
        self.tick+=1;s.update(h,subtitle='Stage two')
        self.assertNotIn('--progress',self.t.calls[-1][0])
        self.tick+=1;s.ask('Question')
        self.tick+=1;s.notify('Notice')
        self.tick+=1;done=s.activity('Done')['handle']
        self.tick+=1;s.finish(done,'Finished')
        self.store.revoke('test')
        s.close()
        clears=[c for c in self.t.calls if c[0][:2]==['activity','clear']]
        self.assertEqual(len(clears),2)
        self.assertTrue(all(c[1]=='a'*64 for c in clears))
        s.close()
        with self.assertRaises(IslandError):s.notify('closed')
    def test_private_files(self):
        self.session('display')
        path=self.store.root/'test.json'
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        path.chmod(0o644)
        with self.assertRaises(PolicyError):self.store.authorize('test')
if __name__=='__main__':unittest.main()
