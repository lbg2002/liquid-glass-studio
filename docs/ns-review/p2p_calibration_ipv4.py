"""Only the calibration radio's per-interface IPv4 forwarding knob.
Fixed root-owned prior-value journal; no all/default changes, no IP address
or route configuration. Requires exact exclusive DOWN base.
"""
from contextlib import contextmanager
import os
import stat
from pathlib import Path
from helper_cleanup import _dir_fd
from p2p_helper_ipc import encode_obj,_obj,must
FILE="owned-l2-ipv4-plan.json"

def write_plan(directory,name,index,prior,*,_uid=0,_run_root=Path("/run")):
    must(type(prior) is int and prior in (0,1),"CalibrationForwardingState")
    data=encode_obj({"iface":name,"index":index,"prior":prior})
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:must(os.write(f,data)==len(data),"CalibrationForwardingState");os.fsync(f)
        finally:os.close(f)
        os.fsync(fd)
    finally:os.close(fd)

def read_plan(directory,*,_uid=0,_run_root=Path("/run")):
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            s=os.fstat(f)
            must(stat.S_ISREG(s.st_mode) and s.st_uid==_uid and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 0<s.st_size<=512,"CalibrationForwardingState")
            raw=os.read(f,513);must(len(raw)==s.st_size,"CalibrationForwardingState")
            d=_obj(raw)
            must(type(d) is dict and set(d)=={"iface","index","prior"} and type(d["prior"]) is int and d["prior"] in (0,1),"CalibrationForwardingState")
            return d["iface"],d["index"],d["prior"]
        finally:os.close(f)
    finally:os.close(fd)

class BaseForwarding:
    def __init__(self,base):
        self.base=base
    def _fd(self,flags):
        b=self.base
        must(b.same(b.name,b.index),"CalibrationForwardingState")
        fd=os.open(Path("/proc/sys/net/ipv4/conf")/b.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        try:return os.open("forwarding",flags|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
        finally:os.close(fd)
    def read(self):
        fd=self._fd(os.O_RDONLY)
        try:return int(os.read(fd,16).strip())
        finally:os.close(fd)
    def write(self,val):
        b=self.base
        must(type(val) is int and val in (0,1) and b.down(b.name,b.index),"CalibrationForwardingState")
        fd=self._fd(os.O_WRONLY)
        try:return os.write(fd,(str(val)+"\n").encode())==2
        finally:os.close(fd)

def restore(plan,base,forward):
    name,index,prior=plan
    must((name,index)==(base.name,base.index) and base.down(name,index),"CalibrationForwardingRestore")
    current=forward.read()
    if current==prior:return True
    must(current==0 and forward.write(prior) and forward.read()==prior,"CalibrationForwardingRestore")
    return True

@contextmanager
def no_forwarding(directory,base):
    f=BaseForwarding(base)
    must(base.down(base.name,base.index),"CalibrationForwardingState")
    prior=f.read();write_plan(directory,base.name,base.index,prior)
    try:
        must(f.write(0) and f.read()==0,"CalibrationForwardingState")
        yield lambda:f.read()==0
    finally:restore((base.name,base.index,prior),base,f)
