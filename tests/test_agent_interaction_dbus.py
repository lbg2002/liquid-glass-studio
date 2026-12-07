import json,os,subprocess,sys,time,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
CLI=[sys.executable,str(ROOT/'bin'/'liquid-ctl')]
def call(*args,ok=True,env=None):
    r=subprocess.run(CLI+list(args),text=True,capture_output=True,timeout=12,env=env)
    if ok:
        assert r.returncode==0,(args,r.stderr,r.stdout)
        return json.loads(r.stdout)
    assert r.returncode!=0,(args,r.stdout)
    return r.stderr
server=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
try:
    for _ in range(40):
        r=subprocess.run(CLI+['capabilities'],text=True,capture_output=True,timeout=5)
        if r.returncode==0:break
        time.sleep(.1)
    else:raise RuntimeError('Service not ready')
    assert json.loads(r.stdout)['ask']
    a=call('ask','choice','--app','qa','--id','qa:choice','--title','Choose','--option','first:First','--option','second:Second','--timeout','5')
    assert a['status']=='answered' and a['action']=='second' and 'token' not in a
    b=call('ask','input','--app','qa','--id','qa:input','--title','Input','--timeout','5','--no-wait')
    env=dict(os.environ,LIQUID_ACTIVITY_TOKEN=b['token'])
    call('watch','qa:input','--token','0'*64,'--timeout','0',ok=False)
    time.sleep(.5) # reply may arrive before the watcher
    r=call('watch','qa:input','--timeout','5',env=env)
    assert r['status']=='answered' and r['text']=='private-answer'
    assert 'private-answer' not in json.dumps(call('activity','list'))
    d=call('ask','approve','--app','qa','--id','qa:deny','--title','Continue?','--body','Operation details','--timeout','5')
    assert d['status']=='denied' and d['action']=='deny'
    x=call('ask','confirm','--app','qa','--id','qa:dismiss','--title','Dismiss','--timeout','5')
    assert x['status']=='dismissed'
    x=call('ask','confirm','--app','qa','--id','qa:timeout','--title','Timeout','--timeout','1')
    assert x['status']=='timed_out'
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'card.json'
        path.write_text(json.dumps({'id':'qa:card','title':'Card','components':[{'type':'metric','label':'Tests','value':'21/21'},{'type':'button','id':'done','label':'Done'}]}))
        x=call('card','show','--file',str(path))
        env=dict(os.environ,LIQUID_ACTIVITY_TOKEN=x['token'])
        r=call('watch','qa:card','--timeout','5',env=env)
        assert r['status']=='answered' and r['action']=='done'
        path.write_text(json.dumps({'id':'qa:bad','title':'Bad','components':[{'type':'button','id':'x','label':'X','command':'run'}]}))
        call('card','show','--file',str(path),ok=False)
    # A pending watcher may disconnect; a new process can resume with the same token.
    x=call('ask','confirm','--app','qa','--id','qa:disconnect','--title','Wait','--timeout','8','--no-wait')
    env=dict(os.environ,LIQUID_ACTIVITY_TOKEN=x['token'])
    waiter=subprocess.Popen(CLI+['watch','qa:disconnect','--timeout','6'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        time.sleep(.3)
        call('watch','qa:disconnect','--timeout','1',env=env,ok=False)
    finally:
        waiter.terminate();waiter.communicate(timeout=5)
    time.sleep(.3)
    assert call('watch','qa:disconnect','--timeout','0.2',env=env)['status']=='pending'
    call('activity','clear','qa:disconnect',env=env)
    assert call('watch','qa:disconnect','--timeout','0',env=env)['status']=='cancelled'
    print('AGENT_INTERACTION_DBUS_OK')
finally:
    server.terminate();server.wait(timeout=5)
