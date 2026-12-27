"""Unprivileged owner-operated L2 helper adapter, separate from production.
Independent observer process survives helper termination, and root helper
also maintains its own guard. No file/TCP data-plane methods.
"""
import multiprocessing
import os
from pathlib import Path
import re
import socket
import stat
import time
from p2p_parent_helper import ParentHelper,service_command,HELPER
from p2p_helper_ipc import must,encode_obj
from p2p_l2_runtime import peer_wire,peer_from_wire
from p2p_calibration_netlink import Observer,Observations

def installed_measurement():
    # Reject stale review3/4 installations before consent and handoff.
    # This unprivileged comparison cannot authorize root execution.
    import hashlib
    from privileged_install_guard import ROOT, _manifest, _read_trusted, Refused
    try:
        manifest = _manifest(_read_trusted(ROOT/"SHA256SUMS",4096))
        for name, expected in manifest.items():
            installed = _read_trusted(ROOT/name,1024*1024)
            if hashlib.sha256(installed).hexdigest() != expected:
                return False
            if installed != Path(__file__).with_name(name).read_bytes():
                return False
        return True
    except (OSError, Refused):
        return False

def _observer_main(pipe,name,index,deadline):
    # Spawn, not fork: no parent credential memory inherited. This separate
    # process never accepts raw network secrets or emits netlink content.
    state=Observations(index,name.encode("ascii"))
    observer=None
    try:
        observer=Observer(state,armed=True,isolated_owner=lambda:socket.if_nametoindex(name)==index,deadline=deadline,host_measurement=True)
        observer.start();pipe.send(("ready",True))
        while time.monotonic()<deadline:
            if pipe.poll(.2):
                try:cmd=pipe.recv()
                except EOFError:
                    # Parent SIGKILL: keep independent bounded observation
                    # until deadline. No admission proof can be issued.
                    while time.monotonic()<deadline and state.clean():time.sleep(.2)
                    break
                if cmd=="probe":pipe.send(("probe",state.clean()))
                elif cmd=="finish":
                    good=observer.finish();observer=None
                    pipe.send(("finish",good));return
                else:break
    except Exception:
        try:pipe.send(("error",False))
        except Exception:pass
    finally:
        if observer is not None:observer.finish()
        pipe.close()

class ProcessObserver:
    def __init__(self,name,index,deadline):
        ctx=multiprocessing.get_context("spawn")
        self.pipe,child=ctx.Pipe()
        self.proc=ctx.Process(target=_observer_main,args=(child,name,index,deadline),daemon=False)
        self.proc.start();child.close()
        if not self._recv("ready",3):
            self.pipe.close();self.proc.terminate();self.proc.join(1)
            must(False,"CalibrationObserverUnverified")
    def _recv(self,kind,timeout):
        try:return self.pipe.poll(timeout) and self.pipe.recv()==(kind,True)
        except (EOFError,OSError):return False
    def check(self):
        try:
            if not self.proc.is_alive():return False
            self.pipe.send("probe");return self._recv("probe",.7)
        except (EOFError,OSError):return False
    def finish(self):
        good=False
        try:
            self.pipe.send("finish");good=self._recv("finish",2)
        except (EOFError,OSError):pass
        self.pipe.close();self.proc.join(2)
        if self.proc.is_alive():self.proc.terminate();self.proc.join(1);good=False
        return good

class MeasurementHelper(ParentHelper):
    def __init__(self,*,role,allow_unwired_go=False,observer_factory=ProcessObserver,**kw):
        must(role in ("GO","client"),"CalibrationUnarmed")
        must(type(allow_unwired_go) is bool and (not allow_unwired_go or role=="GO"),"CalibrationUnarmed")
        self.unwired_go=allow_unwired_go
        self.role=role;self.observer_factory=observer_factory;self.observer=None;self.fixture=None
        self.observation_ok=None
        super().__init__(install_check=kw.pop("install_check",installed_measurement),**kw)
    def command(self):
        argv=service_command(self.unit)
        must(argv[-1]=="--serve","CalibrationUnarmed")
        return argv[:-1]+["--measure-l2"]
    def prepare_frame(self,link):
        name,index,local_mac=link
        d={"role":self.role,"measurement_only":True,"user_approved_risk":True,
                  "prepare":{"device":self.device,"base":name,"index":index,"local_mac":local_mac}}
        if self.unwired_go:d["unwired_go"]=True
        return b"M"+encode_obj(d)
    def join_known_group(self):
        must(self.released and self.deadline>time.monotonic(),"SharedOwnershipNotReleased")
        payload=(b"G"+self.peer.encode("ascii")) if self.role=="GO" else (b"J"+peer_wire(self.peer))
        self.peer=None
        must(self._exchange(payload,self.deadline-10)==b"O","CalibrationObserverUnverified")
        payload=None
        name,index,_=self.prepared_link
        self.observer=self.observer_factory(name,index,self.deadline)
        raw=self._exchange(b"A",self.deadline-5)
        if self.role=="GO":
            must(raw.startswith(b"T"),"CalibrationGoNotVerified")
            self.fixture=peer_from_wire(raw[1:])
        else:must(raw==b"L","CalibrationGroupUnverified")
        self.endpoint=("L2",0) # no actual endpoint or FD, for stop protocol only
        return self
    def guard(self):
        try:return self.endpoint is not None and self.observer is not None and self.observer.check() and self.proc.poll() is None and self._exchange(b"V",min(self.deadline-1,time.monotonic()+7))==b"Y"
        except Exception:return False
    def associated(self):
        must(self.role=="GO" and self.guard(),"CalibrationObserverUnverified")
        return self._exchange(b"W",min(self.deadline-1,time.monotonic()+5))==b"Y"
    def _finish_reply(self):
        if not super()._finish_reply():
            return False
        self.channel.send(b"X")
        self.completed=True
        return True

    def stop_owned(self):
        self.completed=False
        # Monitor until helper has actually cleaned; observation failure
        # cannot erase cleanup proof or prevent NM restoring its baseline.
        clean=super().stop_owned()
        if self.observer is not None:
            self.observation_ok=self.observer.finish() and clean and self.completed and self.proc.returncode==0;self.observer=None
        self.fixture=None
        return clean
