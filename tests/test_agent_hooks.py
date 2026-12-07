import json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island.hooks import HookAdapter,plan
from liquid_island.policy import GrantStore,PolicyError
class Transport:
    def __init__(self):self.calls=[]
    def call(self,args,token=None):
        self.calls.append((args,token))
        return {'ok':True,'id':args[2],'token':'a'*64}
class TestHooks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.now=100;self.store=GrantStore(Path(self.tmp.name)/'grants',clock=lambda:self.now)
        self.t=Transport();self.h=HookAdapter(self.store,self.t,clock=lambda:self.now)
    def event(self,kind,session='session-one',turn='turn-one'):
        return {'hook_event_name':kind,'session_id':session,'turn_id':turn,'prompt':'SECRET PROMPT','tool_input':{'secret':'SECRET TOOL'}}
    def test_permissions(self):
        self.store.grant('codex',['display'])
        with self.assertRaises(PolicyError):self.h.handle('codex',self.event('UserPromptSubmit'))
        self.assertEqual(self.t.calls,[])
    def test_lifecycle_and_privacy(self):
        self.store.grant('codex',['display','hooks'])
        self.assertTrue(self.h.handle('codex',self.event('UserPromptSubmit')))
        self.assertFalse(self.h.handle('codex',self.event('UserPromptSubmit')))
        self.assertNotIn('--progress',self.t.calls[0][0])
        self.assertIn('--silent',self.t.calls[0][0])
        self.assertFalse(self.h.handle('codex',self.event('Stop',turn='old-turn')))
        path=self.store.root/'.hook-state-codex'
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        self.assertNotIn('SECRET',path.read_text());self.assertNotIn('session-one',path.read_text())
        self.assertTrue(self.h.handle('codex',self.event('Stop')))
        self.assertEqual(self.t.calls[-1][1],'a'*64)
        self.assertFalse(path.exists())
        self.assertFalse(self.h.handle('codex',self.event('Stop')))
    def test_scope_rotation_and_expiry(self):
        self.store.grant('zcode',['display','hooks'])
        self.h.handle('zcode',self.event('UserPromptSubmit'))
        self.store.grant('zcode',['display','hooks'],replace=True)
        self.assertFalse(self.h.handle('zcode',self.event('Stop')))
        self.now+=301
        self.assertTrue(self.h.handle('zcode',self.event('UserPromptSubmit')))
        self.store.revoke('zcode')
        with self.assertRaises(PolicyError):self.h.handle('zcode',self.event('Stop'))
    def test_throttled_renewal(self):
        self.store.grant('codex',['display','hooks'])
        self.h.handle('codex',self.event('UserPromptSubmit'))
        self.now+=100
        self.assertFalse(self.h.handle('codex',self.event('PostToolUse')))
        self.assertEqual(len(self.t.calls),1)
        self.now+=120
        self.assertFalse(self.h.handle('codex',self.event('PostToolUse',turn='old-turn')))
        self.assertTrue(self.h.handle('codex',self.event('PostToolUse')))
        self.assertEqual(self.t.calls[-1][0][:2],['activity','update'])
        self.assertFalse(self.h.handle('codex',self.event('PostToolUse')))
        self.h.handle('codex',self.event('Stop'))
        self.assertFalse(self.h.handle('codex',self.event('PostToolUse')))
        self.assertIn('PostToolUse',plan('codex',renew=True)['hooks'])
        self.assertNotIn('PostToolUse',plan('codex')['hooks'])
    def test_plan(self):
        self.assertEqual(set(plan('codex')['hooks']),{'UserPromptSubmit','Stop','Interrupt','SessionEnd'})
        self.assertEqual(plan('zcode')['hooks']['Stop'][0]['hooks'][0]['type'],'process')
        with self.assertRaises(PolicyError):plan('dsh')
if __name__=='__main__':unittest.main()
