"""Composable privileged single-base P2P session. DEFAULT BLOCKED.

This is the narrow actual backend intended for an installed reviewed
root-owned helper. No CLI or automatic network action. The caller must use
an independently armed, verified systemd watchdog and separately approved
single-card handoff; the fixed installation guard intentionally refuses the
current developer checkout. No anonymous/global/shared supplicant calls.
"""
from contextlib import contextmanager, ExitStack
from pathlib import Path
import os
import re
import select
import socket
import stat
import time

from base_iface_ipv6_guard import guarded_ipv6
from base_iface_ipv6_state import BaseIpv6,write_plan as write_ipv6
from helper_cleanup import write_plan as write_ip
from isolated_p2p_control import Peer,join,targeted_bss
from p2p_scoped_ip import acquire_dhcp,ScopedIp
from p2p_ip_mutator import ExactIp,_query,canon
from private_supplicant_owner import PrivateSupplicant,shared_released
from private_wpa_ctrl import PrivateWpaControl,ControlError
from privileged_install_guard import ROOT,verify_install
from same_base_p2p import configure_private_controls,verify_live_group

class Blocked(RuntimeError):pass
def must(ok,code):
    if not ok:raise Blocked(code)

def _ipv6_baseline():
    # Only effective route/rule/DNS views in-process. Never emit values.
    return (canon(_query("-6","route","show","table","all")),
            canon(_query("-6","rule","show")),Path("/etc/resolv.conf").read_bytes())

def _match_control_paths(ctrl_dir,base):
    allowed={base,("p2p-dev-"+base)[:15]}
    actual=set()
    for entry in ctrl_dir.iterdir():
        s=os.lstat(entry)
        must(entry.name in allowed and s.st_uid==0 and stat.S_ISSOCK(s.st_mode) and not s.st_mode&0o007,"PrivateControlUnsafe")
        actual.add(entry.name)
        os.chmod(entry,0o600)
        t=os.lstat(entry)
        must((s.st_dev,s.st_ino)==(t.st_dev,t.st_ino) and stat.S_IMODE(t.st_mode)==0o600,"PrivateControlUnsafe")
    must(base in actual,"PrivateControlUnavailable")
    return tuple(sorted(actual))

class Combined:
    """Send requests to exact base socket, receive events from both known
    base and management sockets. No global control interface."""
    def __init__(self,controls,supplicant):self.controls,self.supplicant=controls,supplicant
    def request(self,data):return self.controls[0].request(data)
    def event(self,deadline):
        sockets=[c.events.sock for c in self.controls]
        r,_,_=select.select(sockets,[],[],max(0,deadline-time.monotonic()))
        if not r:return None
        for c in self.controls:
            if c.events.sock in r:
                try:return c.event(deadline)
                except ControlError:raise Blocked("PrivateEventFailed") from None
        return None
    def terminate_owned(self):return self.supplicant.stop()

class LeaseView:
    def __init__(self,check):self.check=check
    def valid(self):return self.check() is True

def _connect_exact(group,index,host,local,port):
    must(type(port) is int and 0<port<65536 and socket.if_nametoindex(group)==index,"LinkInvalid")
    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    try:
        s.settimeout(3)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,group.encode()+b"\0")
        s.setsockopt(socket.SOL_SOCKET,socket.SO_DONTROUTE,1)
        must(s.getsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,16).rstrip(b"\0")==group.encode(),"SocketBindingFailed")
        s.bind((local,0));s.connect((host,port))
        must(s.getpeername()==(host,port) and s.getsockname()[0]==local and socket.if_nametoindex(group)==index,"LinkInvalid")
        return s
    except BaseException:s.close();raise

@contextmanager
def session(*,armed=False,same_base_runtime_certified=False,device,base,index,local_mac,
            ssid,psk,offered_mac,ap_bssid,frequency,port,allow_directed_scan=False,
            allow_gateway_candidate=False):
    # The certification is deliberately not issued by current preflight.
    # It must be a separately authorized and verified installed experiment.
    must(armed is True and same_base_runtime_certified is True and verify_install() is True,
         "PrivilegedP2pUnarmed")
    supp=PrivateSupplicant(armed=True,device=device,name=base,index=index,mac=local_mac)
    owner=lambda *_:shared_released(device,base,index,local_mac)
    ipv6=BaseIpv6(base,index,armed=True,owned=owner)
    must(ipv6.set_down(),"BaseNotDownOwned")
    directory=supp.dir
    def ipv6_journal(name,ifindex,keys,values,target):
        return write_ipv6(directory,name,ifindex,keys,values,target)
    held=[]
    with guarded_ipv6(armed=True,same_base_proven=True,iface=base,index=index,owner=ipv6.same,
                      down=ipv6.down,read=ipv6.read,write=ipv6.write,register_watchdog=ipv6_journal,
                      read_host_baseline=_ipv6_baseline) as ipv6_ok:
        try:
            path=supp.start()
            names=_match_control_paths(path.parent,base)
            ordered=(base,)+tuple(n for n in names if n!=base)
            clients=directory/"clients";clients.mkdir(mode=0o700,exist_ok=False)
            alive=lambda:supp.guard() and owner() and ipv6_ok()
            lease=LeaseView(alive)
            with ExitStack() as controls:
                ctrl=[controls.enter_context(PrivateWpaControl(armed=True,server_path=path.parent/name,
                             client_dir=clients,expected_pid=supp.proc.pid,lease=lease)) for name in ordered]
                must(configure_private_controls(ctrl,armed=True,owner=alive),"PrivateConfigUnverified")
                must(_match_control_paths(path.parent,base)==names,"PrivateControlChanged")
                c=Combined(ctrl,supp)
                go_device=targeted_bss(c,ssid=ssid,bssid=ap_bssid,offered_mac=offered_mac,
                           freq=frequency,owner_guard=alive,allow_directed_scan=allow_directed_scan)
                peer=Peer(ssid,psk,go_device,ap_bssid,frequency);psk=None
                verify=lambda group,p:verify_live_group(c,base,index,p,owner=alive,group=group,
                                                  role="client",deadline=supp.deadline)
                with join(c,peer,armed=True,owner_guard=alive,verify_group=verify,
                          verify_clean=supp.cleanup_verified,
                          timeout=min(20,supp.deadline-time.monotonic()-15)) as group:
                    must(group==base and verify(group,peer) is True,"GroupIdentityMismatch")
                    group_guard=lambda:alive() and verify(group,peer) is True
                    dhcp=acquire_dhcp(iface=base,ifindex=index,armed=True,owner_guard=group_guard,
                                  hook=ROOT/"dhcp_lease_hook.py",allow_gateway_candidate=allow_gateway_candidate)
                    plan=ScopedIp(base,index,dhcp)
                    registered=[False]
                    def watchdog(p,_):
                        registered[0]=write_ip(directory,p)
                        return registered[0]
                    ip=ExactIp(plan,armed=True,owner_guard=group_guard,cleanup_registered=lambda p:registered[0] and p is plan)
                    with plan.activate(armed=True,owner_guard=group_guard,preflight=ip.preflight,
                                       mutate=ip.mutate,verify=ip.verify,cleaned=ip.cleaned,watchdog=watchdog) as route_guard:
                        def connect():
                            must(len(held)<3 and route_guard() is True,"GroupLeaseInvalid")
                            s=_connect_exact(base,index,dhcp.host,dhcp.local,port)
                            try:
                                must(route_guard() is True,"GroupLeaseInvalid")
                                held.append(s);return s
                            except BaseException:s.close();raise
                        connect.guard=route_guard;connect.endpoint=(dhcp.host,port)
                        try:yield connect
                        finally:
                            for s in held:s.close()
        finally:
            clean=supp.stop()
            must(clean and supp.cleanup_verified() and ipv6.set_down() and ipv6.restore_managed_type(),"GroupCleanupUnverified")
