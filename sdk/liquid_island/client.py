"""Scoped SDK for trusted local hosts, using the existing validated CLI."""
import json
import math
import os
from pathlib import Path
import secrets
import runpy
import subprocess
import tempfile
import threading
import time
import weakref

from .policy import GrantStore, PolicyError, profile_name, acquire_component_lock, component_lock
from .monitor import AgentMonitor, audited

ROOT=Path(__file__).resolve().parents[2]
CONFIG_KEYS=frozenset(('island-idle-style','island-signature-text','island-signature-color',
    'island-signature-bold','island-weather-card-mode','island-weather-left','island-weather-right',
    'island-weather-solar-tint','island-weather-show-city','island-weather-compact',
    'island-expand-trigger','island-animation-style','island-whale-period-sec'))
class IslandError(RuntimeError):
    def __init__(self,message,code='INVALID_REQUEST'):
        super().__init__(message)
        self.code=code

SAFE_ERRORS={
    'INVALID_REQUEST':'Invalid local tool parameters or session handle',
    'INVALID':'Activity payload rejected by the desktop',
    'FORBIDDEN':'Activity ownership rejected',
    'NOT_FOUND':'Activity expired, dismissed or not found',
    'EXISTS':'Activity already exists',
    'LIMIT':'Too many managed activities',
    'RATE_LIMIT':'Request rate limited; wait before retrying',
    'IMMUTABLE':'Interactive activity cannot be edited',
    'REJECTED':'Desktop refused the activity',
    'RENDER_FAILED':'Desktop failed to update the activity view; see GNOME Shell journal',
    'DBUS_FAILED':'Desktop D-Bus call failed; check liquid-ctl doctor',
    'LOCAL_INTERFACE':'Local interface failed; check liquid-ctl doctor',
}
def transport_error(exc):
    code=getattr(exc,'code','LOCAL_INTERFACE')
    if code not in SAFE_ERRORS:code='LOCAL_INTERFACE'
    return IslandError(SAFE_ERRORS[code],code)

class CliTransport:
    def __init__(self,cli_path=None,python='/usr/bin/python3'):
        self.cli=Path(cli_path or ROOT/'bin'/'liquid-ctl').resolve()
        self.python=python
    def call(self,args,token=None,timeout=8):
        env=dict(os.environ)
        env.pop('LIQUID_ACTIVITY_TOKEN',None)
        if token is not None:env['LIQUID_ACTIVITY_TOKEN']=token
        # No shell; command and executable are selected only by trusted code.
        try:
            result=subprocess.run([self.python,str(self.cli),*args],env=env,capture_output=True,text=True,timeout=timeout)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise IslandError('Local CLI unavailable or timed out') from exc
        if result.returncode:raise IslandError('Local CLI rejected request; check liquid-ctl doctor and parameters')
        try:return json.loads(result.stdout)
        except ValueError as exc:raise IslandError('Invalid local CLI response') from exc
    def card(self,payload,token=None):
        # Private short-lived file; the model cannot choose paths.
        with tempfile.TemporaryDirectory(prefix='liquid-card-') as directory:
            path=Path(directory)/'card.json'
            with path.open('x',encoding='utf-8') as stream:
                json.dump(payload,stream,ensure_ascii=False,allow_nan=False)
            return self.call(['card','show' if token is None else 'update','--file',str(path)],token)

class DirectTransport:
    """Reuse the same typed CLI validators in process, without shell or subprocess."""
    def __init__(self):
        from gi.repository import Gio, GLib
        self.api=runpy.run_path(str(ROOT/'bin'/'liquid-ctl'))
        self.api['gio_modules']()
    def call(self,args,token=None,timeout=8):
        try:
            return self.api['execute_agent_local'](args,token,rpc_timeout=timeout)
        except (ValueError,OSError,RuntimeError,SystemExit) as exc:
            raise transport_error(exc) from exc
    def card(self,payload,token=None):
        try:
            return self.api['execute_card_local'](payload,token)
        except (ValueError,OSError,RuntimeError,SystemExit) as exc:
            raise transport_error(exc) from exc

def default_transport():
    # Compatibility for existing isolated MCP venvs without distro PyGObject.
    # Do not retry mutations through another transport after dispatch.
    try:return DirectTransport()
    except ImportError:return CliTransport()

def bounded_text(value,limit,required=True):
    if not isinstance(value,str) or len(value.encode('utf-16-le',errors='surrogatepass'))>2*limit or '\0' in value or (required and not value.strip()):
        raise IslandError('Invalid text or length')
    return value
def seconds(value,max_value=120,min_value=1):
    if type(value) not in (int,float) or not math.isfinite(value) or not min_value<=value<=max_value:
        raise IslandError('Duration outside permitted range')
    return value
def fraction(value):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:raise IslandError('Progress must be 0–1')
    return value

class AgentSession:
    """One profile per instance. Model-visible handles are not D-Bus tokens."""
    def __init__(self,profile,store=None,transport=None,clock=time.monotonic):
        self.profile=profile_name(profile);self.store=store or GrantStore()
        self.transport=transport or default_transport()
        self.monitor=AgentMonitor(self.store)
        self.clock=clock;self.generation=self.store.authorize(profile)['generation']
        self.handles={};self._last_mutation=-math.inf;self._lock=threading.RLock();self._closed=False
        self._runtime_lease=weakref.finalize(self,os.close,acquire_component_lock(self.store))
    def _check(self,scope=None):
        if self._closed:raise IslandError('Session closed')
        return self.store.authorize(self.profile,self.generation,scope)
    def _mutation(self,scope):
        self._check(scope)
        now=self.clock()
        if now-self._last_mutation<.5:raise IslandError('Rate limited: wait at least 500ms between mutations','RATE_LIMIT')
        self._last_mutation=now
    def _new(self):
        now=self.clock()
        for h,row in list(self.handles.items()):
            if row['until']<=now:self.handles.pop(h,None)
        active=sum(row['activeUntil']>now for row in self.handles.values())
        if active>=8:raise IslandError('At most eight active handles per session','LIMIT')
        # Preserve recent results without consuming active capacity; bounded retention.
        while len(self.handles)>=32:
            oldest=next((h for h,row in self.handles.items() if row['activeUntil']<=now),None)
            if oldest is None:raise IslandError('Handle capacity exhausted')
            self.handles.pop(oldest)
        return self.profile+':'+secrets.token_hex(12)
    def _track(self,result,scope,ttl,kind):
        if not isinstance(result,dict) or result.get('ok') is not True or not isinstance(result.get('token'),str) or not isinstance(result.get('id'),str):
            raise IslandError('Invalid activity creation response')
        h=secrets.token_hex(12)
        now=self.clock()
        self.handles[h]={'id':result['id'],'token':result['token'],'scope':scope,'activeUntil':now+ttl,'until':now+ttl+120,'kind':kind}
        return {'ok':True,'handle':h,'expiresAtMs':result.get('expiresAtMs')}
    def _owned(self,handle):
        if not isinstance(handle,str) or handle not in self.handles:raise IslandError('Unknown session handle')
        row=self.handles[handle]
        if row['until']<=self.clock():
            self.handles.pop(handle,None);raise IslandError('Handle expired')
        self._check(row['scope'])
        return row
    @audited
    def capabilities(self):
        with self._lock:
            grant=self._check()
            api=self.transport.call(['capabilities','--json'])
            self._check()
            return {'profile':self.profile,'scopes':grant['scopes'],'expiresAt':grant['expiresAt'],
                'apiVersion':api.get('api',{}).get('apiVersion'),'managedActivities':'managed-agent-activities' in api.get('api',{}).get('capabilities',[]),'ask':bool(api.get('ask')),'cards':bool(api.get('interactiveCards')),
                'multiForm':'multi-form-v1' in api.get('api',{}).get('capabilities',[]),
                'maxTTLSeconds':120,'maxHandles':8,'maxRetainedHandles':32,'configKeys':sorted(CONFIG_KEYS),'transport':'direct-gio' if isinstance(self.transport,DirectTransport) else 'cli-compatible'}
    @audited
    def weather(self,period='current'):
        with self._lock:
            self._check('weather.read')
            if period not in ('current','hourly','weekly'):raise IslandError('Invalid weather period')
            result=self.transport.call(['weather',period,'--json'])
            self._check('weather.read');return result
    @audited
    def refresh_weather(self):
        with self._lock:
            self._mutation('weather.refresh')
            return self.transport.call(['weather','refresh','--json'])
    @audited
    def config_get(self,key):
        with self._lock:
            self._check('config.read')
            if key not in CONFIG_KEYS:raise IslandError('Configuration key not exposed')
            result=self.transport.call(['config','get',key,'--json'])
            self._check('config.read');return result
    @audited
    def config_set(self,key,value,dry_run=True):
        with self._lock:
            self._mutation('config.write')
            if key not in CONFIG_KEYS or type(dry_run) is not bool:raise IslandError('Configuration key not exposed')
            if type(value) not in (str,bool,int,float):raise IslandError('Expected scalar value')
            raw=value if isinstance(value,str) else json.dumps(value,allow_nan=False)
            bounded_text(raw,256,False)
            return self.transport.call(['config','set',key,'--json',*(['--dry-run'] if dry_run else []),'--',raw])
    @audited
    def view(self,mode):
        with self._lock:
            self._mutation('view')
            if mode not in ('expand','collapse'):raise IslandError('Invalid view mode')
            return self.transport.call(['island',mode,'--json'])
    @audited
    def notify(self,title,body='',ttl=15):
        with self._lock:
            self._check('display')
            ttl=seconds(ttl)
            title=bounded_text(title,160)
            body=bounded_text(body,500,False)
            id=self._new()
            self._mutation('display')
            r=self.transport.call(['notify','--app',self.profile,'--id',id,'--title='+bounded_text(title,160),
                '--body='+bounded_text(body,500,False),'--ttl',str(ttl),'--json'])
            return self._track(r,'display',ttl,'notify')
    @audited
    def activity(self,title,progress=None,ttl=120):
        with self._lock:
            self._mutation('display');ttl=seconds(ttl);id=self._new()
            r=self.transport.call(['activity','create',id,'--source',self.profile,'--title='+bounded_text(title,160),
                '--kind','progress',*(['--progress',str(fraction(progress))] if progress is not None else []),'--ttl',str(ttl),'--json'])
            return self._track(r,'display',ttl,'activity')
    @audited
    def update(self,handle,progress=None,subtitle='',ttl=120):
        with self._lock:
            row=self._owned(handle)
            if row['kind']!='activity':raise IslandError('Only progress activities can be updated')
            self._mutation('display');ttl=seconds(ttl)
            self.transport.call(['activity','update',row['id'],*(['--progress',str(fraction(progress))] if progress is not None else []),
                '--subtitle='+bounded_text(subtitle,240,False),'--ttl',str(ttl),'--json'],row['token'])
            row['activeUntil']=self.clock()+ttl
            row['until']=row['activeUntil']+120
            return {'ok':True,'handle':handle}
    @audited
    def finish(self,handle,title):
        with self._lock:
            row=self._owned(handle)
            if row['kind']!='activity':raise IslandError('Only progress activities can be finished')
            self._mutation('display')
            self.transport.call(['activity','finish',row['id'],'--title='+bounded_text(title,160),'--ttl','12','--json'],row['token'])
            row['kind']='finished'
            row['activeUntil']=self.clock()+12
            row['until']=row['activeUntil']+120
            return {'ok':True,'handle':handle}
    @audited
    def card(self,title,components,body='',color='#8EDBFF',ttl=120):
        with self._lock:
            self._check('display');ttl=seconds(ttl);id=self._new()
            if not isinstance(components,list) or not 1<=len(components)<=8:raise IslandError('Expected 1–8 components')
            interactive=any(isinstance(x,dict) and x.get('type')=='button' for x in components)
            if interactive:self._check('interact')
            payload={'id':id,'title':bounded_text(title,80 if interactive else 160),'body':bounded_text(body,240,False),
                'sourceLabel':self.profile,'accentHex':bounded_text(color,7),'ttlMs':math.ceil(ttl*1000),'components':components}
            if len(json.dumps(payload,ensure_ascii=False))>12000:raise IslandError('Card too large')
            self._mutation('display')
            r=self.transport.card(payload)
            return self._track(r,'interact' if interactive else 'display',ttl,'card')
    @audited
    def ask(self,title,mode='confirm',body='',options=None,placeholder='',ttl=120):
        with self._lock:
            self._mutation('interact');ttl=seconds(ttl);id=self._new()
            if mode not in ('confirm','choice','multi','form','input','approve'):raise IslandError('Invalid question mode')
            args=['ask',mode,'--app',self.profile,'--id',id,'--title='+bounded_text(title,80),
                '--body='+bounded_text(body,240,mode=='approve'),'--timeout',str(ttl),'--no-wait','--json']
            if mode in ('choice','multi','form'):
                if not isinstance(options,list) or not 2<=len(options)<=3:raise IslandError('Expected 2–3 choices')
                for option in options:
                    if not isinstance(option,dict) or set(option)!= {'id','label'}:raise IslandError('Expected id and label')
                    key=bounded_text(option['id'],48)
                    if ':' in key:raise IslandError('Invalid choice ID')
                    args+=['--option='+key+':'+bounded_text(option['label'],32)]
            elif options is not None:raise IslandError('Options only for choice')
            if mode=='input' and placeholder:args+=['--placeholder='+bounded_text(placeholder,80)]
            r=self.transport.call(args)
            return self._track(r,'interact',ttl,'ask')
    @audited
    def result(self,handle,wait_seconds=0,*,rpc_timeout=None):
        # Wait at most five seconds so revocation is rechecked before releasing
        # a reply. Do not hold the session lock during the blocking D-Bus wait.
        with self._lock:
            row=dict(self._owned(handle));seconds(wait_seconds,5,0)
        if rpc_timeout is None:rpc_timeout=wait_seconds+8
        seconds(rpc_timeout,13,.05)
        # A concurrent close can release the session lease while this read
        # remains in flight. Retain an independent shared lease until RPC exit.
        with component_lock(self.store):
            r=self.transport.call(['watch',row['id'],'--timeout',str(wait_seconds),'--json'],row['token'],timeout=rpc_timeout)
        with self._lock:
            self._check(row['scope'])
            if self.handles.get(handle,{}).get('id')!=row['id']:raise IslandError('Handle closed')
            # Only documented fields; never expose the internal ID/token.
            out={k:r[k] for k in ('ok','status','type','action','selections','fields','text','reason','atMs','expiresAtMs') if k in r}
            if r.get('ok') is True and r.get('status') in ('answered','denied','dismissed','timed_out','cancelled','unavailable'):
                current=self.handles[handle]
                current['activeUntil']=min(current['activeUntil'],self.clock())
                current['until']=min(current['until'],self.clock()+120)
            return out
    @audited
    def clear(self,handle):
        with self._lock:
            row=self._owned(handle);self._mutation(row['scope'])
            self.transport.call(['activity','clear',row['id'],'--json'],row['token'])
            self.handles.pop(handle,None)
            return {'ok':True}

    def _discard_activity(self,handle):
        """Terminal-only cleanup for a locally owned progress handle.

        Like close(), this cannot create/update an activity. Do not consume
        the shared mutation interval: the handle can be removed only once.
        The normal public clear and update/finish limits are unchanged.
        """
        with self._lock:
            row=self._owned(handle)
            if row['kind']!='activity':raise IslandError('Only unfinished progress activities can be discarded')
            self.transport.call(['activity','clear',row['id'],'--json'],row['token'],timeout=4)
            self.handles.pop(handle,None)
            return {'ok':True}

    def close(self):
        """Owner lifecycle cleanup: only own unfinished tasks and questions.
        No new operations after close, including if a grant was revoked."""
        with self._lock:
            if self._closed:return
            self._closed=True
            now=self.clock()
            rows=[dict(r) for r in self.handles.values() if r['activeUntil']>now and r['kind'] in ('activity','ask','card')]
            self.handles.clear()
        try:
            for row in rows:
                try:self.transport.call(['activity','clear',row['id'],'--json'],row['token'],timeout=4)
                except IslandError:pass # TTL remains the crash/failure fallback.
        finally:self._runtime_lease()

    def __enter__(self):return self
    def __exit__(self,*_args):self.close()
