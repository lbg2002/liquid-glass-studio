"""Root-owned one-interface IPv6 state and watchdog plan, not enabled.

Real sysctl access is restricted to one already-owned, DOWN physical base
interface and the two fixed keys. No global sysctl path or arbitrary command.
Independent StopPost must authenticate the stopped unit's immutable journal.
"""
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
from p2p_cleanup_budget import remaining

from base_iface_ipv6_guard import KEYS,TARGET,Blocked,must
from helper_cleanup import _dir_fd

FILE="owned-ipv6-plan.json"

def _validate(obj):
    must(type(obj) is dict and set(obj)=={"version","iface","index","original"} and obj["version"]==1,"Ipv6PlanInvalid")
    name,index,original=obj["iface"],obj["index"],obj["original"]
    must(type(name) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",name) and name not in ("all","default","lo") and
         type(index) is int and index>1 and type(original) in (list,tuple) and len(original)==2 and
         type(original[0]) is int and original[0] in (0,1,2) and type(original[1]) is int and original[1] in (0,1),
         "Ipv6PlanInvalid")
    return name,index,tuple(original)

def write_plan(directory,name,index,keys,original,target,*,_uid=0,_run_root=Path("/run")):
    must(tuple(keys)==KEYS and tuple(target)==TARGET,"Ipv6PlanInvalid")
    obj={"version":1,"iface":name,"index":index,"original":list(original)}
    _validate(obj)
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            data=json.dumps(obj,separators=(",",":")).encode()
            must(os.write(f,data)==len(data),"Ipv6PlanWrite")
            os.fsync(f)
        finally:os.close(f)
        os.fsync(fd)
        return True
    finally:os.close(fd)

def read_plan(directory,*,_uid=0,_run_root=Path("/run")):
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            s=os.fstat(f)
            must(stat.S_ISREG(s.st_mode) and s.st_uid==_uid and stat.S_IMODE(s.st_mode)==0o600 and
                 s.st_nlink==1 and 0<s.st_size<=512,"Ipv6PlanInvalid")
            raw=os.read(f,513)
            must(len(raw)==s.st_size,"Ipv6PlanInvalid")
            return _validate(json.loads(raw))
        finally:os.close(f)
    finally:os.close(fd)

class BaseIpv6:
    def __init__(self,name,index,*,armed=False,owned):
        _validate({"version":1,"iface":name,"index":index,"original":[0,0]})
        must(armed is True and os.geteuid()==0 and owned(name,index) is True,"Ipv6GuardUnarmed")
        self.name,self.index,self.owned=name,index,owned
    def same(self,name,index):
        try:return (name==self.name and index==self.index and socket.if_nametoindex(name)==index and self.owned(name,index) is True)
        except Exception:return False
    def down(self,name,index):
        if not self.same(name,index):return False
        try:
            flags=int((Path("/sys/class/net")/name/"flags").read_text().strip(),16)
            return not flags&1
        except Exception:return False
    def set_down(self):
        must(self.same(self.name,self.index),"BaseNotOwned")
        result=subprocess.run(["/usr/sbin/ip","link","set","dev",self.name,"down"],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=remaining(2),
            env={"PATH":"/usr/sbin:/usr/bin","LC_ALL":"C"})
        return result.returncode==0 and self.down(self.name,self.index)
    def restore_known_mac(self,original):
        must(self.same(self.name,self.index) and self.down(self.name,self.index) and
             type(original) is str and re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}",original),"BaseNotDownOwned")
        raw=bytes.fromhex(original.replace(":",""))
        must(any(raw) and not raw[0]&1,"BaseMacInvalid")
        path=Path("/sys/class/net")/self.name/"address"
        if path.read_text().strip().upper()==original:return True
        r=subprocess.run(["/usr/sbin/ip","link","set","dev",self.name,"address",original],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         timeout=remaining(2),env={"PATH":"/usr/sbin:/usr/bin","LC_ALL":"C"})
        return r.returncode==0 and self.same(self.name,self.index) and self.down(self.name,self.index) and path.read_text().strip().upper()==original
    def restore_managed_type(self,*,calibration_go=False):
        must(self.same(self.name,self.index) and self.down(self.name,self.index),"BaseNotDownOwned")
        def typ():
            r=subprocess.run(["/usr/sbin/iw","dev",self.name,"info"],capture_output=True,timeout=remaining(2),check=True)
            m=re.search(rb"(?m)^\s*type (\S+)\s*$",r.stdout)
            return m[1] if m else b""
        current=typ()
        if current==b"managed":return True
        must(current==b"P2P-client" or (calibration_go is True and current==b"P2P-GO"),"BaseTypeUnexpected")
        r=subprocess.run(["/usr/sbin/iw","dev",self.name,"set","type","managed"],stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=remaining(2),
                         env={"PATH":"/usr/sbin:/usr/bin","LC_ALL":"C"})
        return r.returncode==0 and self.same(self.name,self.index) and self.down(self.name,self.index) and typ()==b"managed"
    def _open(self,name,key,flags):
        must(key in KEYS and self.same(name,self.index),"Ipv6ScopeInvalid")
        base=Path("/proc/sys/net/ipv6/conf")/name
        fd=os.open(base,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        try:return os.open(key,flags|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
        finally:os.close(fd)
    def read(self,name,key):
        fd=self._open(name,key,os.O_RDONLY)
        try:return int(os.read(fd,16).strip())
        finally:os.close(fd)
    def write(self,name,key,value):
        must(self.down(name,self.index) and ((key=="accept_ra" and value in (0,1,2)) or
             (key=="disable_ipv6" and value in (0,1))),"Ipv6ScopeInvalid")
        fd=self._open(name,key,os.O_WRONLY)
        try:return os.write(fd,(str(value)+"\n").encode())==2
        finally:os.close(fd)

def restore_plan(plan,*,armed=False,owned,down,write,read):
    """Watchdog cleanup only when exact base identity and ownership are still
    independently proven. Reject external alterations; restore only our two
    values. Does not itself start/stop anything or modify global settings.
    """
    name,index,original=plan
    _validate({"version":1,"iface":name,"index":index,"original":list(original)})
    must(armed is True and owned(name,index) is True and down(name,index) is True,"Ipv6CleanupUnowned")
    for key,orig,target in reversed(list(zip(KEYS,original,TARGET))):
        must(owned(name,index) is True and down(name,index) is True,"Ipv6CleanupUnowned")
        actual=read(name,key)
        if actual==orig:continue
        must(actual==target and write(name,key,orig) is True and read(name,key)==orig,"Ipv6CleanupConflict")
    return True
