import json,os,subprocess,sys,time,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
CLI=[sys.executable,str(ROOT/'bin'/'liquid-ctl')]
def call(*args,ok=True,env=None):
    r=subprocess.run(CLI+list(args),text=True,capture_output=True,timeout=6,env=env)
    if ok:
        assert r.returncode==0,(args,r.stderr,r.stdout)
        return json.loads(r.stdout) if r.stdout.strip() else None
    assert r.returncode!=0,(args,r.stdout)
    return r.stderr
server=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
try:
    for _ in range(40):
        r=subprocess.run(CLI+['capabilities'],text=True,capture_output=True,timeout=5)
        if r.returncode==0:break
        time.sleep(.1)
    else:raise RuntimeError('D-Bus service did not start: '+r.stderr)
    api=json.loads(r.stdout)['api']
    assert api['apiVersion']=='1.3' and 'island-activation-v1' in api['capabilities']
    a=call('activity','create','qa:live','--title','hello','--ttl','10','--progress','0.2')
    env=dict(os.environ,LIQUID_ACTIVITY_TOKEN=a['token'])
    assert len(a['token'])==64
    time.sleep(.3)
    call('activity','update','qa:live','--progress','0.7',env=env)
    rows=call('activity','list')['activities']
    assert len(rows)==1 and rows[0]['title']=='hello' and rows[0]['progress']==.7
    assert a['token'] not in json.dumps(rows)
    call('activity','clear','qa:live','--token','0'*64,ok=False)
    call('clear','agent:qa:live',ok=False)
    call('push','agent:qa:live','--title','overwrite',ok=False)
    call('activity','finish','qa:live','--title','done',env=env)
    assert call('activity','list')['activities'][0]['title']=='done'
    call('activity','clear','qa:live',env=env)
    assert not call('activity','list')['activities']
    call('notify','--app','qa','--id','qa:expiry','--title','expire','--ttl','1')
    time.sleep(1.3)
    assert not call('activity','list')['activities']
    call('push','legacy','--title','legacy','--ttl','5')
    call('clear','legacy')
    # Same local CLI commands used by a real agent, on a private test session bus.
    with tempfile.TemporaryDirectory() as folder:
        card=Path(folder)/'progress.json'
        stage=lambda value: [{'type':'progress','label':'校验布局','value':value}]
        payload={'id':'qa:meter','kind':'progress','title':'布局检查','components':stage(0)}
        card.write_text(json.dumps(payload))
        env=dict(os.environ,LIQUID_ACTIVITY_TOKEN=call('card','show','--file',str(card))['token'])
        for value in [.28,.65]:
            time.sleep(.31)
            card.write_text(json.dumps({'id':payload['id'],'components':stage(value)}))
            call('card','update','--file',str(card),env=env)
            row=call('activity','list')['activities'][0]
            assert row['components'][0]['value']==value and 'progress' not in row
        time.sleep(.31)
        card.write_text(json.dumps({'id':payload['id'],'progress':.68,'components':stage(.68)}))
        call('card','update','--file',str(card),env=env)
        row=call('activity','list')['activities'][0]
        assert row['progress']==row['components'][0]['value']==.68
        call('activity','finish',payload['id'],'--title','完成',env=env)
        row=call('activity','list')['activities'][0]
        assert row['kind']=='status' and row['progress']==1 and row['components'][0]['value']==.68
        call('activity','clear',payload['id'],env=env)
    print('AGENT_PROGRESS_CLI_ROUNDTRIP_OK')
    print('AGENT_DBUS_ROUNDTRIP_OK')
finally:
    server.terminate()
    server.wait(timeout=5)
