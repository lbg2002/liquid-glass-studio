"""Privileged owned-supplicant lifecycle prototype (unarmed, inert import).

Only for a locally approved transient system service. Does not use global
wpa_supplicant control sockets or D-Bus methods to alter the shared daemon.
Calls here must not run until the single-PHY checkpoint/handoff protocol and
a separately authorized installed helper establish ownership.
"""
from pathlib import Path
import os
import re
import socket
import stat
import subprocess
import time
from p2p_cleanup_budget import remaining


class Blocked(RuntimeError):pass


def must(ok,code):
    if not ok:raise Blocked(code)


def system_bus():
    from gi.repository import Gio,GLib
    b=Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
    return b,Gio,GLib


def dbus_call(b,g,v,owner,path,iface,method,params):
    return b.call_sync(owner,path,iface,method,params,None,g.DBusCallFlags.NO_AUTO_START,max(1,int(remaining(2)*1000)),None).unpack()


def root_owner(b,g,v,name):
    p="/org/freedesktop/DBus";i="org.freedesktop.DBus"
    x,=dbus_call(b,g,v,i,p,i,"GetNameOwner",v.Variant("(s)",(name,)))
    uid,=dbus_call(b,g,v,i,p,i,"GetConnectionUnixUser",v.Variant("(s)",(x,)))
    must(uid==0 and x.startswith(":"),"ServiceOwnerUnverified")
    return x


def prop(b,g,v,owner,path,iface,key):
    return dbus_call(b,g,v,owner,path,"org.freedesktop.DBus.Properties","Get",v.Variant("(ss)",(iface,key)))[0]


def address_families_ok(value):
    expected={"AF_UNIX","AF_NETLINK","AF_INET","AF_INET6","AF_PACKET"}
    return (isinstance(value,(list,tuple)) and len(value)==2 and value[0] is True and
            type(value[1]) is list and len(value[1])==len(expected) and set(value[1])==expected)


def supervised_deadline(*,cleanup=False):
    """Read service-side control properties; no process start or privilege.
    The helper must be an actual root transient system unit with bounded
    lifetime and exact cgroup cleanup, not merely an environment flag.
    """
    must(os.geteuid()==0,"PrivilegeRequired")
    b,g,v=system_bus();manager="org.freedesktop.systemd1"
    owner=root_owner(b,g,v,manager)
    path,=dbus_call(b,g,v,owner,"/org/freedesktop/systemd1",manager+".Manager","GetUnitByPID",v.Variant("(u)",(os.getpid(),)))
    q=lambda i,k:prop(b,g,v,owner,path,manager+i,k)
    ident=q(".Unit","Id")
    must(bool(re.fullmatch(r"liquidsend-p2p-[0-9a-f]{32}\.service",ident)) and q(".Unit","Transient") is True,
         "SupervisorUnverified")
    must(q(".Service","KillMode")=="control-group" and q(".Service","TimeoutStopUSec")==20_000_000 and
         q(".Service","NoNewPrivileges") is True,"SupervisorUnverified")
    # Main service must have exact independently configured post-stop entry
    # before touching network. Verification is against the system manager.
    from p2p_parent_helper import PY,HELPER
    cmds=q(".Service","ExecStopPost")
    must(len(cmds)==1 and len(cmds[0])==10 and cmds[0][0]==PY and
         cmds[0][1]==[PY,"-I","-B",HELPER,"--cleanup"] and cmds[0][2] is False,"SupervisorUnverified")
    must(q(".Service","LimitCORE")==0 and q(".Service","UMask")==0o077,"SupervisorUnverified")
    must(address_families_ok(q(".Service","RestrictAddressFamilies")),"SupervisorUnverified")
    must(q(".Service","CapabilityBoundingSet")==((1<<12)|(1<<13)) and
         q(".Service","ProtectSystem")=="strict" and q(".Service","ProtectHome")=="yes" and
         q(".Service","PrivateTmp") is True,"SupervisorUnverified")
    runtime=q(".Service","RuntimeMaxUSec")
    start=q(".Unit","ActiveEnterTimestampMonotonic")
    must(type(runtime) is int and 0<runtime<=80_000_000,"SupervisorUnverified")
    if cleanup:
        must(q(".Service","MainPID")==0 and q(".Service","ControlPID")==os.getpid(),"SupervisorUnverified")
        end=0
    else:
        must(type(start) is int and start>0 and q(".Service","MainPID")==os.getpid(),"SupervisorUnverified")
        end=(start+runtime)/1e6
        must(time.monotonic()<end,"SupervisorExpired")
    dirname=ident.removesuffix(".service")
    must(q(".Service","RuntimeDirectory")==[dirname] and q(".Service","RuntimeDirectoryMode")==0o700 and q(".Service","RuntimeDirectoryPreserve")=="yes",
         "SupervisorUnverified")
    return Path("/run")/dirname,end


def _phy(name):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",name):raise Blocked("InterfaceInvalid")
    try:return (Path("/sys/class/net")/name/"phy80211").resolve(strict=True)
    except OSError:raise Blocked("PhyUnavailable") from None


def shared_released(device,name,index,expected_mac,*,require_mac=True):
    """Root helper's independent, read-only ownership check. No shared
    daemon disconnect/create interface calls; if not observable, fail closed.
    """
    try:
        must(os.geteuid()==0 and socket.if_nametoindex(name)==index,"InterfaceInvalid")
        phy=_phy(name)
        b,g,v=system_bus()
        nm="org.freedesktop.NetworkManager";o=root_owner(b,g,v,nm)
        must(bool(re.fullmatch(r"/org/freedesktop/NetworkManager/Devices/[0-9]+",device)),"DeviceInvalid")
        d=nm+".Device"
        must(prop(b,g,v,o,device,d,"Managed") is False and prop(b,g,v,o,device,d,"State")==10 and
             prop(b,g,v,o,device,d,"Interface")==name and prop(b,g,v,o,device,d,"ActiveConnection")=="/","NmOwnershipNotReleased")
        addr=(Path("/sys/class/net")/name/"address").read_text().strip().upper()
        if require_mac:must(addr==expected_mac,"LocalMacChanged")
        svc="fi.w1.wpa_supplicant1"
        busname="org.freedesktop.DBus"
        has_owner,=dbus_call(b,g,v,busname,"/org/freedesktop/DBus",busname,"NameHasOwner",v.Variant("(s)",(svc,)))
        must(type(has_owner) is bool,"SharedOwnershipUnobservable")
        paths=[]
        if has_owner:
            o=root_owner(b,g,v,svc)
            paths=prop(b,g,v,o,"/fi/w1/wpa_supplicant1",svc,"Interfaces")
        must(type(paths) is list and len(paths)<=16,"SharedOwnershipUnobservable")
        for item in paths:
            other=prop(b,g,v,o,item,svc+".Interface","Ifname")
            must(type(other) is str and other!=name and other!="p2p-dev-"+name,"SharedOwnershipNotReleased")
            # A mysterious or virtual management object cannot be assumed
            # independent. This conservative one-PHY prototype refuses it.
            must(_phy(other)!=phy,"SharedOwnershipNotReleased")
        # Kernel inventory must contain no second interface of this PHY.
        for item in Path("/sys/class/net").iterdir():
            if item.name==name:continue
            p=item/"phy80211"
            if p.is_symlink() or p.exists():
                must(p.resolve(strict=True)!=phy,"ForeignPhyInterface")
        return True
    except Exception:return False


class PrivateSupplicant:
    """Owned process only, rooted in the actual transient service directory.
    Starts no process unless explicitly armed and every ownership gate holds.
    Caller must additionally implement a short-lived private control transport,
    verified group identity and scoped DHCP/route cleanup.
    """
    def __init__(self,*,armed=False,device,name,index,mac):
        must(armed is True,"Unarmed")
        self.dir,self.deadline=supervised_deadline()
        self.device,self.name,self.index,self.mac=device,name,index,mac
        self.proc=None
        self.ctrl=None
    def _directory(self):
        s=os.lstat(self.dir)
        root=os.lstat("/run")
        result=subprocess.run(["findmnt","--noheadings","--output","FSTYPE","--target",str(self.dir)],
                              capture_output=True,text=True,timeout=remaining(2),check=True)
        must(stat.S_ISDIR(root.st_mode) and root.st_uid==0 and not root.st_mode&0o022 and
             result.stdout.strip()=="tmpfs","RuntimeDirectoryUnsafe")
        must(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700,"RuntimeDirectoryUnsafe")
        p=self.dir/"ctrl"
        p.mkdir(mode=0o700,exist_ok=False)
        must(p.resolve().parent==self.dir.resolve(),"RuntimeDirectoryUnsafe")
        return p
    def start(self):
        must(self.proc is None and time.monotonic()+10<self.deadline,"SupervisorExpired")
        must(shared_released(self.device,self.name,self.index,self.mac),"SharedOwnershipNotReleased")
        ctrl=self._directory()
        self.ctrl=ctrl
        # No -c, -I, -u, -g or system bus registration. Empty config in
        # process memory, private control path only, no stdout/stderr logs.
        self.proc=subprocess.Popen(["/usr/sbin/wpa_supplicant","-D","nl80211","-i",self.name,"-C",str(ctrl)],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         close_fds=True,env={"PATH":"/usr/sbin:/usr/bin","LC_ALL":"C"})
        end=min(time.monotonic()+3,self.deadline-5)
        path=ctrl/self.name
        while time.monotonic()<end and self.proc.poll() is None:
            try:
                s=os.lstat(path)
                must(stat.S_ISSOCK(s.st_mode) and s.st_uid==0 and not s.st_mode&0o007,"PrivateControlUnsafe")
                # Private root-only directory, exact own child PID and
                # unchanged inode. No shared control socket is in scope.
                os.chmod(path,0o600)
                after=os.lstat(path)
                must(after.st_ino==s.st_ino and after.st_dev==s.st_dev and stat.S_IMODE(after.st_mode)==0o600,"PrivateControlUnsafe")
                return path
            except FileNotFoundError:time.sleep(.05)
        self.stop()
        raise Blocked("PrivateSupplicantNotReady")
    def guard(self):
        return self.proc is not None and self.proc.poll() is None and time.monotonic()<self.deadline
    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill();self.proc.wait(timeout=1)
        return self.proc is None or self.proc.poll() is not None
    def cleanup_verified(self):
        try:
            if self.proc is not None and self.proc.poll() is None:return False
            phy=_phy(self.name)
            for item in Path("/sys/class/net").iterdir():
                if item.name==self.name:continue
                p=item/"phy80211"
                if (p.is_symlink() or p.exists()) and p.resolve(strict=True)==phy:return False
            if self.ctrl is not None:
                # Control path may already have been removed by daemon. An
                # exact leftover socket is evidence of uncleared ownership.
                try:os.lstat(self.ctrl/self.name);return False
                except FileNotFoundError:pass
            return True
        except Exception:return False
