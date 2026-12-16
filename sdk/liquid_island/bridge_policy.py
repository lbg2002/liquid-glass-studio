"""Independent owner-managed bridge grants; no automatic pairing or public writer."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
from .policy import PolicyError

BROWSER=frozenset(("downloads.read","downloads.match","downloads.control","sensitive.show","notifications.show","files.reveal","files.open","transfer.add","transfer.auto"))
ALLOWED={"browser.chrome":BROWSER,"browser.chromium":BROWSER,"browser.edge":BROWSER,"browser.firefox":BROWSER,"manager":frozenset(("bridge.inspect",)),"page.chrome":frozenset(("pages.preview",))}
HEX32=re.compile(r"[a-f0-9]{32}\Z")
HEX64=re.compile(r"[a-f0-9]{64}\Z")
FLAGS=os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK

def profile(value):
    if not isinstance(value,str) or not HEX32.fullmatch(value):raise PolicyError("Invalid profile")
    return value

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("Duplicate field")
        result[k]=v
    return result

def normalize_scopes(adapter,values):
    if not isinstance(adapter,str) or adapter not in ALLOWED or not isinstance(values,(list,tuple,set,frozenset)) or any(not isinstance(v,str) for v in values):
        raise PolicyError("Invalid scope")
    s=set(values)
    if not s or not s<=ALLOWED[adapter]:raise PolicyError("Scope denied")
    if s&{"downloads.match","downloads.control","files.reveal","files.open","transfer.add","transfer.auto"} and "downloads.read" not in s:raise PolicyError("Read scope required")
    if "transfer.auto" in s and "transfer.add" not in s:raise PolicyError("Transfer scope required")
    return sorted(s)

class BridgeGrantStore:
    def __init__(self,directory=None,clock=time.time):
        self.root=Path(directory) if directory is not None else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"liquid-shell"/"bridge-grants"/"v1"
        self.clock=clock

    @contextlib.contextmanager
    def _dir(self,create=False):
        if not self.root.is_absolute() or ".." in self.root.parts or self.root==Path("/"):raise PolicyError("Unsafe directory")
        fd=os.open("/",os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
        try:
            for i,part in enumerate(self.root.parts[1:]):
                try:child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|FLAGS,dir_fd=fd)
                except FileNotFoundError:
                    if not create:raise PolicyError("No grant")
                    os.mkdir(part,0o700,dir_fd=fd)
                    child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|FLAGS,dir_fd=fd)
                info=os.fstat(child)
                safe=info.st_uid in (0,os.getuid()) and (not info.st_mode&0o022 or (info.st_uid==0 and info.st_mode&stat.S_ISVTX))
                if i==len(self.root.parts)-2:safe=info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o700
                if not safe:
                    os.close(child);raise PolicyError("Unsafe directory")
                os.close(fd);fd=child
            yield fd
        except OSError as e:raise PolicyError("Bridge storage unavailable") from e
        finally:os.close(fd)

    def _file(self,fd,name,flags):
        n=os.open(name,flags|FLAGS,0o600,dir_fd=fd)
        s=os.fstat(n)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=0o600:
            os.close(n);raise PolicyError("Unsafe file")
        return n

    @contextlib.contextmanager
    def _lock(self,create=False):
        with self._dir(create) as fd:
            lock=self._file(fd,".lock",os.O_RDWR|os.O_CREAT)
            try:fcntl.flock(lock,fcntl.LOCK_EX);yield fd
            finally:os.close(lock)

    def _read(self,fd,p,allow_expired=False):
        try:
            with os.fdopen(self._file(fd,profile(p)+".json",os.O_RDONLY),"rb") as s:raw=s.read(8193)
            if len(raw)>8192:raise ValueError()
            d=json.loads(raw,object_pairs_hook=unique)
            if not isinstance(d,dict) or set(d)!={"v","profileRef","adapterId","generation","key","scopes","expiresAt"} or type(d["v"]) is not int or d["v"]!=1 or d["profileRef"]!=p:raise ValueError()
            if not HEX32.fullmatch(d["generation"]) or not HEX64.fullmatch(d["key"]) or type(d["expiresAt"]) is not int or (not allow_expired and d["expiresAt"]<=self.clock()):raise ValueError()
            if not isinstance(d["scopes"],list) or normalize_scopes(d["adapterId"],d["scopes"])!=d["scopes"]:raise ValueError()
            return d
        except (OSError,ValueError,TypeError,KeyError) as e:raise PolicyError("Invalid or expired bridge grant") from e

    def snapshot_local(self, adapters, *, limit=32):
        """Internal trusted loader; never expose this through CLI or D-Bus.

        No directory creation or lock file during reads. Atomic replacement
        plus the runtime's event invalidation prevents stale cache publication.
        Limit scanning even if the directory contains unrelated entries.
        """
        if not isinstance(adapters,(list,tuple,set,frozenset)) or not adapters or any(
                not isinstance(a,str) or a not in ALLOWED for a in adapters):
            raise PolicyError("Invalid adapter selection")
        if type(limit) is not int or not 1<=limit<=32:
            raise PolicyError("Invalid grant limit")
        selected=set(adapters)
        result=[]
        with self._dir() as fd:
            with os.scandir(fd) as entries:
                for i,entry in enumerate(entries):
                    if i>=128:raise PolicyError("Too many grant entries")
                    name=entry.name
                    if not name.endswith(".json") or not HEX32.fullmatch(name[:-5]):
                        continue
                    try:data=self._read(fd,name[:-5])
                    except PolicyError:continue
                    if data["adapterId"] not in selected:continue
                    if len(result)>=limit:raise PolicyError("Too many bridge grants")
                    result.append(data)
        return sorted(result,key=lambda d:d["profileRef"])

    def authorize(self,p,adapter,generation,scope):
        with self._dir() as fd:d=self._read(fd,p)
        if d["adapterId"]!=adapter or d["generation"]!=generation or scope not in d["scopes"]:raise PolicyError("Denied")
        return d

    def issue_local(self,adapter,scopes,*,confirmed=False,hours=8,p=None):
        # Internal future management UI only. No bus or CLI invokes this.
        if confirmed is not True or type(hours) is not int or not 1<=hours<=168:raise PolicyError("Explicit local confirmation required")
        scopes=normalize_scopes(adapter,scopes)
        rotate=p is not None
        p=profile(p) if rotate else secrets.token_hex(16)
        data={"v":1,"profileRef":p,"adapterId":adapter,"generation":secrets.token_hex(16),"key":secrets.token_hex(32),"scopes":scopes,"expiresAt":int(self.clock())+hours*3600}
        name=p+".json"
        with self._lock(True) as fd:
            if rotate:
                if self._read(fd,p,True)["adapterId"]!=adapter:raise PolicyError("Adapter cannot change")
            else:
                try:os.stat(name,dir_fd=fd,follow_symlinks=False)
                except FileNotFoundError:pass
                else:raise PolicyError("Profile collision")
            temp=".grant-"+secrets.token_hex(16)
            try:
                with os.fdopen(self._file(fd,temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL),"w") as s:
                    json.dump(data,s,separators=(",",":"));s.flush();os.fsync(s.fileno())
                os.replace(temp,name,src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)
            finally:
                try:os.unlink(temp,dir_fd=fd)
                except FileNotFoundError:pass
        return {k:v for k,v in data.items() if k!="key"}

    def revoke_local(self,p):
        with self._lock() as fd:
            try:os.unlink(profile(p)+".json",dir_fd=fd);os.fsync(fd);return True
            except FileNotFoundError:return False
