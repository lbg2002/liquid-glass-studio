"""Bounded owner-side smoke test without installing the MCP SDK."""
import json,os,subprocess
from .policy import PolicyError
def probe(entry,host):
    requests=[
        {'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'liquid-probe','version':'1'}}},
        {'jsonrpc':'2.0','method':'notifications/initialized'},
        {'jsonrpc':'2.0','id':2,'method':'tools/list'},
        {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'capabilities','arguments':{}}},
    ]
    env=dict(os.environ);env.pop('LIQUID_ACTIVITY_TOKEN',None)
    try:
        p=subprocess.run([entry['command'],*entry['args']],input=''.join(json.dumps(q)+'\n' for q in requests),text=True,capture_output=True,env=env,timeout=12)
        if p.returncode or len(p.stdout)>196608:raise ValueError('Invalid probe response')
        results={row['id']:row['result'] for line in p.stdout.splitlines() if (row:=json.loads(line)).get('id') in (1,2,3)}
        if results[1]['protocolVersion']!='2025-11-25' or results[3].get('isError'):raise ValueError('Handshake rejected')
        caps=results[3]['structuredContent']
        if caps['profile']!=host or caps['transport']!='direct-gio':raise ValueError('Unexpected profile or transport')
        if not caps.get('managedActivities'):raise PolicyError('Running GNOME extension is outdated; log out and log back in (managed activities unavailable)')
        return {'ok':True,'managedActivities':True,'ask':caps.get('ask',False),'profile':host,'mode':'lite','toolCount':len(results[2]['tools']),'transport':caps['transport'],'apiVersion':caps['apiVersion'],'hostVerified':False}
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:raise PolicyError('Lite MCP handshake failed; check system Gio, grant and extension') from exc
