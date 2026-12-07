"""Real local hooks round trip without a host or desktop UI."""
import json,os,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as directory:
    env=dict(os.environ,XDG_CONFIG_HOME=directory)
    admin=[sys.executable,str(ROOT/'bin'/'liquid-agent')]
    cli=[sys.executable,str(ROOT/'bin'/'liquid-ctl')]
    fixture=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
    def call(args,**kwargs):
        return subprocess.run(args,env=env,capture_output=True,text=True,check=True,timeout=6,**kwargs)
    def rows():return json.loads(call(cli+['activity','list']).stdout)['activities']
    def event(name):
        r=call(admin+['hook','event','--profile','codex'],input=json.dumps({'hook_event_name':name,'session_id':'private-session',
            'turn_id':'test-turn','prompt':'SECRET INPUT','cwd':'/private/path'}))
        assert not r.stdout and not r.stderr,(r.stdout,r.stderr)
    try:
        for _ in range(40):
            try:call(cli+['capabilities']);break
            except subprocess.CalledProcessError:time.sleep(.1)
        else:raise RuntimeError('fixture unavailable')
        call(admin+['grant','codex','--scope','display'])
        event('UserPromptSubmit');assert not rows()
        call(admin+['grant','codex','--scope','display','--scope','hooks','--replace'])
        event('UserPromptSubmit');assert not rows(), 'legacy or unregistered hook must stay inactive'
        marker=Path(directory)/'liquid-shell'/'agent-grants'/'.hooks-install-codex.json'
        marker.write_text(json.dumps({'host':'codex','enabled':True}));marker.chmod(0o600)
        event('UserPromptSubmit')
        current=rows();assert len(current)==1 and current[0]['kind']=='progress' and 'progress' not in current[0],current
        assert current[0]['silent'] is True
        event('UserPromptSubmit');assert len(rows())==1
        event('Stop');assert not rows()
        state=Path(directory)/'liquid-shell'/'agent-grants'/'.hook-state-codex'
        assert not state.exists()
        event('UserPromptSubmit');assert len(rows())==1
        call(admin+['revoke','codex']);event('Stop');assert len(rows())==1 # existing card uses TTL after revoke
        print('AGENT_HOOK_DBUS_OK')
    finally:fixture.terminate();fixture.wait(timeout=5)
