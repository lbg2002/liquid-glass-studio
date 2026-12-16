"""Owner-managed local grants. Not a sandbox against other same-UID programs."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time

SCOPES = frozenset(('weather.read','weather.refresh','display','interact','config.read','config.write','view','hooks'))
PROFILE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,31}\Z')
class PolicyError(RuntimeError):
    pass

def profile_name(name):
    if not isinstance(name,str) or not PROFILE.fullmatch(name):
        raise PolicyError('Invalid profile name (1–32 ASCII characters)')
    return name

class GrantStore:
    def __init__(self, directory=None, clock=time.time):
        self.root = Path(directory) if directory is not None else Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'liquid-shell'/'agent-grants'
        self.clock = clock
    def _directory(self):
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        info=self.root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise PolicyError('Grant directory must be owned by the desktop user and mode 0700')
    def _path(self,name):
        return self.root/(profile_name(name)+'.json')
    def _open_private(self,path,flags,mode=0o600):
        fd=os.open(path,flags|os.O_NOFOLLOW|os.O_CLOEXEC,mode)
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            os.close(fd);raise PolicyError('Grant files must be private regular files')
        return fd
    @contextlib.contextmanager
    def _lock(self):
        self._directory()
        fd=self._open_private(self.root/'.lock',os.O_RDWR|os.O_CREAT)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX)
            yield
        finally:os.close(fd)
    def read(self,name):
        self._directory()
        path=self._path(name)
        try:
            with os.fdopen(self._open_private(path,os.O_RDONLY|os.O_NONBLOCK),'rb') as stream:
                raw=stream.read(8193)
            if len(raw)>8192:raise PolicyError('Grant too large')
            value=json.loads(raw)
        except FileNotFoundError as exc:raise PolicyError('Profile not authorized') from exc
        except (OSError,ValueError) as exc:raise PolicyError('Grant unavailable or invalid') from exc
        if not isinstance(value,dict) or value.get('profile')!=name or type(value.get('expiresAt')) is not int or not isinstance(value.get('generation'),str) or not re.fullmatch(r'[a-f0-9]{32}',value['generation']) or not isinstance(value.get('scopes'),list) or not all(isinstance(s,str) and s in SCOPES for s in value['scopes']):
            raise PolicyError('Invalid grant')
        return value
    def grant(self,name,scopes,hours=8,replace=False):
        name=profile_name(name);scopes=set(scopes)
        if not scopes or not scopes<=SCOPES:raise PolicyError('Explicit valid scopes required')
        if type(hours) is not int or not 0<=hours<=168:raise PolicyError('Grant duration must be 1–168 hours, or 0 for until revoked')
        with self._lock():
            path=self._path(name)
            if (path.exists() or path.is_symlink()) and not replace:
                raise PolicyError('Profile exists; use --replace to rotate authorization')
            data={'profile':name,'generation':secrets.token_hex(16),'scopes':sorted(scopes),'expiresAt':0 if hours==0 else int(self.clock())+hours*3600}
            fd,temp=tempfile.mkstemp(prefix='.grant-',dir=self.root)
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as stream:
                    json.dump(data,stream);stream.flush();os.fsync(stream.fileno())
                os.replace(temp,path)
            finally:
                if os.path.exists(temp):os.unlink(temp)
        return self.public(data)
    def revoke(self,name):
        with self._lock():
            try:self._path(name).unlink();return True
            except FileNotFoundError:return False
    def list(self):
        self._directory()
        out=[]
        for path in sorted(self.root.glob('*.json')):
            try:out.append(self.public(self.read(path.stem)))
            except PolicyError:continue
        return out
    def public(self,data):
        return {'profile':data['profile'],'scopes':data['scopes'],'expiresAt':data['expiresAt'],'active':data['expiresAt']==0 or data['expiresAt']>self.clock()}
    def authorize(self,name,generation=None,scope=None):
        data=self.read(name)
        if data['expiresAt']!=0 and data['expiresAt']<=self.clock():raise PolicyError('Grant expired')
        if generation is not None and data['generation']!=generation:raise PolicyError('Grant rotated; restart the client')
        if scope is not None and scope not in data['scopes']:raise PolicyError('Permission denied: '+scope)
        return data

def acquire_component_lock(store=None,*,exclusive=False):
    """Nonblocking kernel lease for cooperating runtime components.

    Separate from grant and maintenance staging locks. Never unlink the
    lock inode during normal operation; OS closes the descriptor on exit.
    """
    store=store or GrantStore()
    store._directory()
    fd=store._open_private(store.root/'.runtime.lock',os.O_RDWR|os.O_CREAT|os.O_NONBLOCK)
    try:
        fcntl.flock(fd,(fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)|fcntl.LOCK_NB)
        return fd
    except BaseException as exc:
        os.close(fd)
        if isinstance(exc,BlockingIOError):
            raise PolicyError('Close active local components before updating' if exclusive else 'Version maintenance in progress; reopen after completion') from exc
        raise

@contextlib.contextmanager
def component_lock(store=None,*,exclusive=False):
    fd=acquire_component_lock(store,exclusive=exclusive)
    try:yield
    finally:os.close(fd)
