"""Opt-in passive local lifecycle hooks. Never return control decisions to hosts."""
import fcntl
import hashlib
import json
import os
import re
import secrets
import shlex
import sys
import tempfile
import time
from pathlib import Path
from .client import DirectTransport, IslandError
from .policy import GrantStore, PolicyError
from .monitor import AgentMonitor

ROOT=Path(__file__).resolve().parents[2]
HOSTS={'codex':'Codex','zcode':'ZCode','dsh':'DeepSeek Harness'}
EVENTS={'UserPromptSubmit','Stop','Interrupt','SessionEnd','PostToolUse'}
MAX_INPUT=256*1024
MAX_ROWS=16
TTL=300
RENEW_WINDOW=90
def plan(host,renew=False):
    if host not in ('codex','zcode'):raise PolicyError('DSH hook registration is not verified; use MCP or Skill')
    command=['/usr/bin/python3',str(ROOT/'bin/liquid-agent'),'hook','event','--profile',host]
    handler={'type':'command','command':shlex.join(command),'timeout':3} if host=='codex' else {
        'type':'process','command':command[0],'args':command[1:],'timeoutMs':3000}
    events=['UserPromptSubmit','Stop']+(['Interrupt','SessionEnd'] if host=='codex' else [])
    result={name:[{'hooks':[handler]}] for name in events}
    if renew:result['PostToolUse']=[{'matcher':'*','hooks':[handler]}] if host=='zcode' else [{'hooks':[handler]}]
    return {'hooks':result}
def metadata(raw):
    if not isinstance(raw,dict):return None
    event=raw.get('hook_event_name')
    session=raw.get('session_id')
    if not isinstance(event,str) or event not in EVENTS or not isinstance(session,str) or not 1<=len(session)<=256:return None
    turn=raw.get('turn_id')
    if not isinstance(turn,str) or not 1<=len(turn)<=256:turn=''
    # Ignore prompt, paths, tool input/output, assistant content, etc.
    return event,hashlib.sha256(session.encode()).hexdigest(),hashlib.sha256(turn.encode()).hexdigest() if turn else ''
class HookAdapter:
    def __init__(self,store=None,transport=None,clock=time.time):
        self.store=store or GrantStore();self.transport=transport;self.clock=clock
    def _load(self,path):
        try:
            with os.fdopen(self.store._open_private(path,os.O_RDONLY|os.O_NONBLOCK),'rb') as stream:
                raw=stream.read(16385)
        except FileNotFoundError:return {}
        if len(raw)>16384:raise PolicyError('Hook state exceeds bound')
        rows=json.loads(raw)
        if not isinstance(rows,dict):raise PolicyError('Invalid hook state')
        now=self.clock()
        return {k:v for k,v in rows.items() if re.fullmatch(r'[a-f0-9]{64}',k) and isinstance(v,dict)
            and set(v)=={'id','token','generation','turn','until'}
            and isinstance(v['id'],str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,96}',v['id'])
            and isinstance(v['token'],str) and re.fullmatch(r'[a-f0-9]{64}',v['token'])
            and isinstance(v['generation'],str) and re.fullmatch(r'[a-f0-9]{32}',v['generation'])
            and isinstance(v['turn'],str) and type(v['until']) in (int,float) and now<v['until']<=now+TTL+5}
    def _save(self,path,rows):
        if not rows:
            path.unlink(missing_ok=True);return
        fd,tmp=tempfile.mkstemp(prefix='.hook-',dir=self.store.root)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as file:json.dump(rows,file,separators=(',',':'))
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    def handle(self,profile,raw):
        if profile not in HOSTS:raise PolicyError('Unsupported hook profile')
        meta=metadata(raw)
        if not meta:return False
        event,key,turn=meta
        grant=self.store.authorize(profile,scope='hooks')
        self.store.authorize(profile,grant['generation'],'display')
        path=self.store.root/('.hook-state-'+profile)
        lock=self.store._open_private(self.store.root/('.hook-lock-'+profile),os.O_CREAT|os.O_RDWR|os.O_NONBLOCK)
        try:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return False # Do not delay the host for overlapping hooks.
            rows=self._load(path)
            current=rows.get(key)
            if current and current['generation']!=grant['generation']:
                rows.pop(key);current=None
            if event=='PostToolUse':
                # Never resurrect a stale or stopped task. Fast path does not load Gio.
                if not current or (turn and current['turn'] and turn!=current['turn']) or current['until']-self.clock()>RENEW_WINDOW:return False
                self.store.authorize(profile,grant['generation'],'hooks')
                self.store.authorize(profile,grant['generation'],'display')
                transport=self.transport or DirectTransport()
                transport.call(['activity','update',current['id'],'--ttl',str(TTL),'--silent','--json'],current['token'])
                current['until']=self.clock()+TTL;self._save(path,rows)
                return True
            if event!='UserPromptSubmit':
                if not current or (event!='SessionEnd' and turn and current['turn'] and turn!=current['turn']):return False
                self.store.authorize(profile,grant['generation'],'hooks')
                self.store.authorize(profile,grant['generation'],'display')
                transport=self.transport or DirectTransport()
                try:transport.call(['activity','clear',current['id'],'--json'],current['token'])
                finally:
                    rows.pop(key,None);self._save(path,rows)
                AgentMonitor(self.store).safe_record(profile,'hook_stop','ok')
                return True
            if current:
                # Duplicate submit: do not create another card; a new identified
                # turn updates correlation, but never asserts a fake percentage.
                if turn!=current['turn']:
                    current['turn']=turn;self._save(path,rows)
                return False
            if len(rows)>=MAX_ROWS:return False
            self.store.authorize(profile,grant['generation'],'hooks')
            self.store.authorize(profile,grant['generation'],'display')
            transport=self.transport or DirectTransport()
            id=profile+':hook:'+secrets.token_hex(12)
            result=transport.call(['activity','create',id,'--source',profile,'--kind','progress',
                '--title='+HOSTS[profile]+' · 任务进行中','--ttl',str(TTL),'--silent','--json'])
            if result.get('ok') is not True or result.get('id')!=id or not isinstance(result.get('token'),str) or not re.fullmatch(r'[a-f0-9]{64}',result['token']):
                raise IslandError('Invalid hook activity response')
            rows[key]={'id':id,'token':result['token'],'generation':grant['generation'],'turn':turn,'until':self.clock()+TTL}
            try:self._save(path,rows)
            except OSError:
                try:transport.call(['activity','clear',id,'--json'],result['token'])
                except Exception:pass
                raise
            AgentMonitor(self.store).safe_record(profile,'hook_start','ok')
            return True
        finally:os.close(lock)
def event(profile):
    # Hosts supply complete JSON on stdin, but only event and hashed IDs survive.
    # Fail open for the host: no stdout, stderr or permission decisions, even on error.
    try:
        raw=sys.stdin.buffer.read(MAX_INPUT+1)
        if len(raw)>MAX_INPUT:return
        # New opt-in marker in the owned manifest. Legacy registrations remain
        # inert until explicitly re-enabled. Never infer consent from a grant.
        store=GrantStore();store._directory()
        with os.fdopen(store._open_private(store.root/('.hooks-install-'+profile+'.json'),os.O_RDONLY|os.O_NONBLOCK),'rb') as stream:
            record=json.loads(stream.read(16385))
        if not isinstance(record,dict) or record.get('host')!=profile or record.get('enabled') is not True:return
        HookAdapter(store).handle(profile,json.loads(raw))
    except Exception:pass
