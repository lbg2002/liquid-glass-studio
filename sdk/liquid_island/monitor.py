"""Bounded local metadata journal and process leases. No message content is recorded."""
import contextlib
import fcntl
import json
import os
import re
import secrets
import tempfile
import time
from functools import wraps
from .policy import GrantStore, PolicyError, profile_name

OPERATIONS=frozenset(('capabilities','weather','refresh_weather','config_get','config_set','view','notify','activity','update','finish','card','ask','result','clear','connect','disconnect','grant','revoke','hook_start','hook_stop'))
OUTCOMES=frozenset(('ok','denied','failed','started','closed'))
MAX_EVENTS=128

class AgentMonitor:
    def __init__(self,store=None):
        self.store=store or GrantStore()
    def _read(self):
        path=self.store.root/'.audit.json'
        try:
            with os.fdopen(self.store._open_private(path,os.O_RDONLY|os.O_NONBLOCK),'rb') as file:
                raw=file.read(65537)
            if len(raw)>65536:return []
            rows=json.loads(raw)
        except FileNotFoundError:return []
        if not isinstance(rows,list):return []
        return [r for r in rows[-MAX_EVENTS:] if isinstance(r,dict) and set(r)=={'profile','operation','outcome','at'} and isinstance(r['profile'],str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,31}',r['profile']) and isinstance(r['operation'],str) and r['operation'] in OPERATIONS and isinstance(r['outcome'],str) and r['outcome'] in OUTCOMES and type(r['at']) is int]
    def events(self):
        with self.store._lock():
            return list(reversed(self._read()))
    def record(self,profile,operation,outcome,coalesce_seconds=0):
        profile_name(profile)
        if operation not in OPERATIONS or outcome not in OUTCOMES:raise PolicyError('Invalid audit metadata')
        with self.store._lock():
            try:rows=self._read()
            except (ValueError,UnicodeError):rows=[]
            row={'profile':profile,'operation':operation,'outcome':outcome,'at':int(time.time())}
            # Coalesce identical events in a second to reduce write amplification.
            if rows and rows[-1]==row:return
            if coalesce_seconds and rows and outcome=='ok':
                last=rows[-1]
                if all(last[k]==row[k] for k in ('profile','operation','outcome')) and 0<=row['at']-last['at']<coalesce_seconds:return
            rows=(rows+[row])[-MAX_EVENTS:]
            fd,tmp=tempfile.mkstemp(prefix='.audit-',dir=self.store.root)
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as file:json.dump(rows,file,separators=(',',':'))
                os.replace(tmp,self.store.root/'.audit.json')
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
    def safe_record(self,*args,**kwargs):
        try:self.record(*args,**kwargs)
        except (OSError,ValueError,PolicyError):pass
    def clear(self):
        with self.store._lock():
            (self.store.root/'.audit.json').unlink(missing_ok=True)
    @contextlib.contextmanager
    def session(self,profile,generation):
        self.store.authorize(profile,generation)
        name='.session-'+secrets.token_hex(16)
        path=self.store.root/name
        with self.store._lock():
            fd=self.store._open_private(path,os.O_RDWR|os.O_CREAT|os.O_EXCL)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                os.write(fd,json.dumps({'profile':profile,'generation':generation,'startedAt':int(time.time())}).encode())
            except BaseException:
                os.close(fd);path.unlink(missing_ok=True);raise
        self.safe_record(profile,'connect','started')
        try:yield
        finally:
            with self.store._lock():
                path.unlink(missing_ok=True)
                os.close(fd)
            self.safe_record(profile,'disconnect','closed')
    def sessions(self):
        rows=[]
        with self.store._lock():
            for path in self.store.root.glob('.session-*'):
                if not re.fullmatch(r'\.session-[a-f0-9]{32}',path.name):continue
                try:
                    fd=self.store._open_private(path,os.O_RDWR|os.O_NONBLOCK)
                    try:
                        try:
                            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        except BlockingIOError:
                            data=json.loads(os.read(fd,4096))
                            profile=profile_name(data['profile'])
                            active=False
                            try:self.store.authorize(profile,data['generation']);active=True
                            except PolicyError:pass
                            rows.append({'profile':profile,'authorized':active,'startedAt':int(data['startedAt'])})
                        else:
                            # Crashed/exited process: lock automatically released.
                            path.unlink(missing_ok=True)
                    finally:os.close(fd)
                except (OSError,ValueError,KeyError,TypeError,PolicyError):continue
        return rows
    def snapshot(self):
        return {'grants':self.store.list(),'sessions':self.sessions(),'events':self.events()}

def audited(method):
    @wraps(method)
    def wrapped(self,*args,**kwargs):
        outcome='failed';coalesce=0
        try:
            result=method(self,*args,**kwargs)
            outcome='ok'
            if method.__name__=='update' or (method.__name__=='result' and isinstance(result,dict) and result.get('status')=='pending'):
                coalesce=5
            return result
        except PolicyError:
            outcome='denied'
            raise
        finally:
            # Log only names, outcome and time, not arguments/results/IDs.
            self.monitor.safe_record(self.profile,method.__name__,outcome,coalesce_seconds=coalesce)
    return wrapped
