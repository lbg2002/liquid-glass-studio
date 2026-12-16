"""Actual local D-Bus fixture; no GUI, model host or subprocess per update."""
import sys,time,tempfile,subprocess
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island import TaskBridge,GrantStore,IslandError
from liquid_island.client import DirectTransport
server=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
try:
    t=DirectTransport()
    for _ in range(50):
        try:t.call(['capabilities']);break
        except IslandError:time.sleep(.1)
    else:raise RuntimeError('service unavailable')
    with tempfile.TemporaryDirectory() as directory:
        store=GrantStore(Path(directory)/'grants')
        for p in ('lab-a','lab-b'):store.grant(p,['display'])
        with patch('subprocess.run',side_effect=AssertionError('CLI child')):
            with TaskBridge('lab-a',store=store,transport=t,interval=.5,strict=True) as a, TaskBridge('lab-b',store=store,transport=t,interval=.5,strict=True) as b:
                x=a.task('Experiment A',10).start();y=b.task('Build B').start()
                rows=t.call(['activity','list'])['activities']
                assert len(rows)==2,rows
                try:b.session.clear(x.handle)
                except IslandError:pass
                else:raise AssertionError('cross-session access')
                time.sleep(.6)
                assert x.update(7)
                assert y.update(1)
                rows={v['title']:v for v in t.call(['activity','list'])['activities']}
                assert rows['Experiment A']['progress']==.7,rows
                time.sleep(.6)
                assert y.end('failed')
                assert x.end('completed')
                rows=t.call(['activity','list'])['activities']
                assert len(rows)==1 and rows[0]['title']=='Experiment A · 已完成',rows
            with TaskBridge('lab-b',store=store,transport=t) as b:
                z=b.task('Revoked').start()
                store.revoke('lab-b')
                time.sleep(2.1)
                assert not z.update(1) and z.state=='detached'
            assert all(v['title']!='Revoked' for v in t.call(['activity','list'])['activities'])
    print('LB_SDK_DBUS_OK')
finally:
    server.terminate();server.wait(timeout=5)
