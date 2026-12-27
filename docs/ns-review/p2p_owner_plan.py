"""Immutable root-owned temporary owner metadata, no phone secrets.
Used only by the fixed independent service's ExecStopPost."""
import os
import stat
import re
from pathlib import Path
from helper_cleanup import _dir_fd
from p2p_helper_ipc import parse_prepare,encode_obj,Blocked,must,_obj
FILE="owned-base-plan.json"
def _owner(raw):
    d=_obj(raw)
    must(type(d) is dict,"OwnerPlanInvalid")
    identity=d.pop("hardware_identity",None)
    role=d.pop("calibration_role",None)
    must(role is None or role in ("GO","client"),"OwnerPlanInvalid")
    must(type(identity) is str and bool(re.fullmatch(r"[0-9a-f]{64}",identity)),"OwnerPlanInvalid")
    return parse_prepare(encode_obj(d))|{"hardware_identity":identity}|({"calibration_role":role} if role is not None else {})
def write_owner(directory,p,*,_uid=0,_run_root=Path("/run")):
    raw=encode_obj(p);_owner(raw)
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            must(os.write(f,raw)==len(raw),"OwnerPlanWrite")
            os.fsync(f)
        finally:os.close(f)
        os.fsync(fd)
    finally:os.close(fd)
def read_owner(directory,*,_uid=0,_run_root=Path("/run")):
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            s=os.fstat(f)
            must(stat.S_ISREG(s.st_mode) and s.st_uid==_uid and stat.S_IMODE(s.st_mode)==0o600 and
                 s.st_nlink==1 and 0<s.st_size<=512,"OwnerPlanInvalid")
            data=os.read(f,513);must(len(data)==s.st_size,"OwnerPlanInvalid")
            return _owner(data)
        finally:os.close(f)
    finally:os.close(fd)
