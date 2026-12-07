"""Actual one-click config + SDK-free smoke test in isolated session."""
import json,os,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island.integrations import Integrations
from liquid_island.policy import GrantStore
with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp);os.environ['XDG_CONFIG_HOME']=str(home/'config')
    store=GrantStore();manager=Integrations(home,store)
    fixture=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
    try:
        for _ in range(40):
            q=subprocess.run([sys.executable,str(ROOT/'bin/liquid-ctl'),'capabilities'],capture_output=True,timeout=5)
            if q.returncode==0:break
            time.sleep(.1)
        else:raise RuntimeError('D-Bus fixture not ready')
        for host in ('codex','zcode','dsh'):
            store.grant(host,['display'])
            manager.apply(host,mode='lite')
            r=manager.probe(host)
            assert r['ok'] and r['toolCount']==14 and not r['hostVerified'],r
            manager.apply(host,remove=True)
        print('LITE_INTEGRATION_DBUS_OK')
    finally:fixture.terminate();fixture.wait(timeout=5)
