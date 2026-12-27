"""Unprivileged parent adapter for fixed installed root helper and
independent systemd transient service. Not used by current G13 entry.
No command accepts an arbitrary executable/path or puts PSK in argv.
"""
from pathlib import Path
import ipaddress
import os
import re
import socket
import struct
import subprocess
import time
import uuid

from p2p_helper_ipc import Channel,Blocked,must,encode_obj,parse_error

HELPER="/usr/libexec/liquidsend-native-p2p/helper.py"
PY="/usr/bin/python3"
SYSTEMD="/usr/bin/systemd-run"

def service_command(unit):
    must(type(unit) is str and re.fullmatch(r"liquidsend-p2p-[0-9a-f]{32}\.service",unit),"UnitInvalid")
    runtime=unit.removesuffix(".service")
    return [SYSTEMD,"--unit="+unit,"--service-type=exec","--pipe","--wait","--quiet",
            "--property=RuntimeMaxSec=80s","--property=TimeoutStopSec=20s","--property=KillMode=control-group",
            "--property=NoNewPrivileges=yes","--property=LimitCORE=0","--property=UMask=0077","--property=CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW",
            "--property=ProtectSystem=strict","--property=ProtectHome=yes","--property=PrivateTmp=yes",
            "--property=RestrictAddressFamilies=AF_UNIX AF_NETLINK AF_INET AF_INET6 AF_PACKET",
            "--property=RuntimeDirectory="+runtime,"--property=RuntimeDirectoryMode=0700","--property=RuntimeDirectoryPreserve=yes",
            "--property=ExecStopPost="+PY+" -I -B "+HELPER+" --cleanup",
            PY,"-I","-B",HELPER,"--serve"]

def installed():
    # Read-only unprivileged precheck. Privileged entry additionally checks
    # every root-owned parent/file, manifest and package hash.
    import stat
    try:
        from p2p_hardware_certification import certification_present
        if not certification_present():return False
        p=Path(HELPER)
        for d in (p,*p.parents):
            s=os.lstat(d)
            if s.st_uid!=0 or s.st_mode&0o022:return False
            if d==p and not stat.S_ISREG(s.st_mode):return False
            if d!=p and not stat.S_ISDIR(s.st_mode):return False
        return True
    except OSError:return False

def stop_post_verified(active,main_pid,control_pid,records):
    """Official systemd ExecStopPost signature a(sasbttttuii)."""
    if active not in ("failed","inactive") or main_pid!=0 or control_pid!=0 or len(records)!=1:return False
    row=records[0]
    return (len(row)==10 and row[0]==PY and row[1]==[PY,"-I","-B",HELPER,"--cleanup"]
            and row[2] is False and row[4]>0 and row[6]>=row[4] and row[7]>0 and row[8]==1 and row[9]==0)

def _read_watchdog(unit):
    """Read-only verified system manager status; missing/could not verify
    never counts as cleanup. No command executions or unit mutations."""
    try:
        from private_supplicant_owner import system_bus,root_owner,dbus_call,prop
        b,g,v=system_bus();manager="org.freedesktop.systemd1"
        owner=root_owner(b,g,v,manager)
        path,=dbus_call(b,g,v,owner,"/org/freedesktop/systemd1",manager+".Manager","GetUnit",v.Variant("(s)",(unit,)))
        q=lambda suffix,key:prop(b,g,v,owner,path,manager+suffix,key)
        return q(".Unit","Id")==unit and q(".Unit","Transient") is True and stop_post_verified(
            q(".Unit","ActiveState"),q(".Service","MainPID"),q(".Service","ControlPID"),q(".Service","ExecStopPost"))
    except Exception:return False


def _root_sender(unit,pid,uid):
    if uid!=0 or pid<=1:return False
    try:
        from private_supplicant_owner import system_bus,root_owner,dbus_call,prop
        b,g,v=system_bus();manager="org.freedesktop.systemd1"
        owner=root_owner(b,g,v,manager)
        path,=dbus_call(b,g,v,owner,"/org/freedesktop/systemd1",manager+".Manager","GetUnit",v.Variant("(s)",(unit,)))
        q=lambda suffix,key:prop(b,g,v,owner,path,manager+suffix,key)
        return q(".Unit","Id")==unit and q(".Unit","Transient") is True and q(".Service","MainPID")==pid
    except Exception:return False


def received_socket_ok(s,endpoint,iface):
    try:
        return (s.family==socket.AF_INET and
                s.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_STREAM and
                s.getsockopt(socket.SOL_SOCKET,socket.SO_PROTOCOL)==socket.IPPROTO_TCP and
                s.getsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,16).rstrip(b"\0")==iface.encode("ascii") and
                s.getsockopt(socket.SOL_SOCKET,socket.SO_DONTROUTE)==1 and s.getpeername()==endpoint)
    except Exception:return False


class ParentHelper:
    def __init__(self,*,armed=False,owner_local,device,peer,process_factory=subprocess.Popen,
                 install_check=installed):
        must(armed is True and callable(owner_local) and owner_local() is True and install_check() is True,
             "PrivilegedHelperUnarmed")
        self.device,self.peer=device,peer
        self.process_factory=process_factory
        self.unit="liquidsend-p2p-"+uuid.uuid4().hex+".service"
        self.proc=None;self.channel=None;self.deadline=None;self.endpoint=None;self.released=False;self.prepared_link=None;self.ref=None;self.cleanup_verified=False
    def _pin_unit(self):
        # Holding this exact transient unit reference avoids successful
        # garbage collection before independent ExecStopPost readback.
        from private_supplicant_owner import system_bus,root_owner,dbus_call
        b,g,v=system_bus();manager="org.freedesktop.systemd1"
        owner=root_owner(b,g,v,manager)
        dbus_call(b,g,v,owner,"/org/freedesktop/systemd1",manager+".Manager","RefUnit",v.Variant("(s)",(self.unit,)))
        self.ref=(b,g,v,owner)
    def _release_unit(self):
        if self.ref is None:return
        b,g,v,owner=self.ref;self.ref=None
        try:
            from private_supplicant_owner import dbus_call
            dbus_call(b,g,v,owner,"/org/freedesktop/systemd1","org.freedesktop.systemd1.Manager",
                      "UnrefUnit",v.Variant("(s)",(self.unit,)))
        except Exception:pass
    def _prove_cleanup(self):
        if self.cleanup_verified:return True
        if self.ref is not None and _read_watchdog(self.unit):
            self.cleanup_verified=True;self._release_unit()
        return self.cleanup_verified
    def _exchange(self,cmd,deadline):
        self.channel.send(cmd)
        data,fd=self.channel.recv(deadline)
        if fd is not None:os.close(fd);raise Blocked("UnexpectedFd")
        reason=parse_error(data)
        if reason is not None:
            print("P2P_HELPER_BLOCKED="+reason,flush=True)
            raise Blocked(reason)
        return data
    def command(self):
        return service_command(self.unit)
    def prepare_frame(self,link):
        name,index,local_mac=link
        return b"P"+encode_obj({"device":self.device,"base":name,"index":index,"local_mac":local_mac})
    def prepare(self,link):
        if self.proc is not None:
            must(link==self.prepared_link and self.proc.poll() is None and time.monotonic()+45<self.deadline,"HelperAlreadyStarted")
            return self.deadline
        name,index,local_mac=link
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        try:
            # Prepare may queue before systemd finishes authorization. Enable
            # credentials at the receiving end before the first send.
            child.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            self.channel=Channel(parent,verify_sender=lambda pid,uid,gid:_root_sender(self.unit,pid,uid))
            self.proc=self.process_factory(self.command(),stdin=child.fileno(),stdout=child.fileno(),
                    stderr=subprocess.DEVNULL,close_fds=True)
        except BaseException:
            parent.close()
            self.channel=None
            raise
        finally:child.close()
        data=self._exchange(self.prepare_frame(link),
                            time.monotonic()+60)
        must(len(data)==9 and data[:1]==b"R","PrivilegedHelperNotReady")
        self.deadline=struct.unpack("!d",data[1:])[0]
        self.prepared_link=link
        self._pin_unit()
        must(time.monotonic()+50<self.deadline<=time.monotonic()+80,"HelperWatchdogInvalid")
        return self.deadline
    def release_verified(self,_):
        r=self._exchange(b"C",min(self.deadline,time.monotonic()+3))
        self.released=r==b"Y"
        return self.released
    def join_known_group(self):
        must(self.released and self.deadline>time.monotonic(),"SharedOwnershipNotReleased")
        payload=encode_obj(self.peer)
        try:data=self._exchange(b"J"+payload,self.deadline-5)
        finally:self.peer=None;payload=None
        must(len(data)==7 and data[:1]==b"L","GroupJoinBlocked")
        self.endpoint=(str(ipaddress.IPv4Address(data[1:5])),struct.unpack("!H",data[5:])[0])
        def connect():
            must(self.guard(),"GroupLeaseInvalid")
            self.channel.send(b"S")
            raw,fd=self.channel.recv(min(self.deadline-2,time.monotonic()+5))
            try:
                must(fd is not None and raw==b"F"+ipaddress.IPv4Address(self.endpoint[0]).packed+
                     struct.pack("!H",self.endpoint[1]),"GroupSocketInvalid")
                s=socket.socket(fileno=fd);fd=None
                try:
                    must(received_socket_ok(s,self.endpoint,self.prepared_link[0]),"GroupSocketInvalid")
                    return s
                except BaseException:s.close();raise
            finally:
                if fd is not None:os.close(fd)
        connect.guard=self.guard;connect.endpoint=self.endpoint
        return connect
    def guard(self):
        try:return (self.endpoint is not None and self.proc.poll() is None and time.monotonic()<self.deadline-2 and
                    self._exchange(b"V",min(self.deadline-1,time.monotonic()+3))==b"Y")
        except Exception:return False
    def _finish_reply(self):
        raw,fd=self.channel.recv(min(self.deadline,time.monotonic()+8))
        if fd is not None:
            os.close(fd)
            return False
        return raw==b"D"

    def stop_owned(self):
        if self.channel is not None:
            try:
                self.channel.send(b"Q")
                # If the peer has not joined yet, it may close immediately.
                if self.endpoint is not None:
                    self._finish_reply()
            except Exception:pass
            finally:self.channel.close();self.channel=None
        if self.proc is None:return True
        try:self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:return False
        return self._prove_cleanup()
    def watchdog_gone(self):
        # Confirm exact fixed post-stop program exit0 even when the main
        # helper failed or was killed. No network state is changed here.
        return self.proc is None or self._prove_cleanup()
