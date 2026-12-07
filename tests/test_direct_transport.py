import json,sys,subprocess,time,tempfile
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island.client import DirectTransport,AgentSession
from liquid_island.policy import GrantStore
p=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
try:
    t=DirectTransport()
    for _ in range(40):
        try:t.call(['capabilities']);break
        except Exception:time.sleep(.1)
    else:raise RuntimeError('fixture not ready')
    with tempfile.TemporaryDirectory() as tmp:
        store=GrantStore(Path(tmp)/'grants')
        store.grant('qa',['display','interact'])
        a=AgentSession('qa',store,t)
        with patch('subprocess.run',side_effect=AssertionError('unexpected child process')):
            assert a.capabilities()['transport']=='direct-gio'
            h=a.activity('Direct',.2)['handle']
            time.sleep(.55);a.update(h,.7)
            time.sleep(.55);a.clear(h)
            time.sleep(.55)
            h=a.card('Card',[{'type':'text','value':'Direct native card'}])['handle']
            time.sleep(.55);a.clear(h)
            time.sleep(.55)
            h=a.ask('Timeout',ttl=1)['handle']
            assert a.result(h,3)['status']=='timed_out'
    print('DIRECT_TRANSPORT_OK')
finally:p.terminate();p.wait(timeout=5)
