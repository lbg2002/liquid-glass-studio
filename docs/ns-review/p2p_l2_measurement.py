"""Separate bounded, locally authorized *measurement only* root backend.
No network-layer transfer, DHCP, configured address, route, or production
certificate. Known controlled fixture only. Explicit risk: a surprising
new link may briefly create IPv6 link-local/DAD/MLD before netlink detection.
"""
from contextlib import contextmanager,ExitStack
from pathlib import Path
import json
import os
import re
import socket
import subprocess
import time
from base_iface_ipv6_guard import guarded_ipv6
from base_iface_ipv6_state import BaseIpv6,write_plan as write_ipv6
from p2p_calibration_ipv4 import no_forwarding
from p2p_calibration_go import parse_go_event
from p2p_calibration_netlink import Observer,Observations
from private_supplicant_owner import PrivateSupplicant,shared_released
from private_wpa_ctrl import PrivateWpaControl
from same_base_helper_session import Combined,LeaseView,_match_control_paths
from same_base_p2p import configure_private_controls,verify_live_group
from isolated_p2p_control import Peer,join,targeted_bss,addr,group_event
from p2p_ip_mutator import _query,canon
from p2p_helper_ipc import must

def wired_identity():
    try:
        wired=[]
        for p in Path("/sys/class/net").iterdir():
            if (p/"device").exists() and not (p/"phy80211").exists() and (p/"type").read_text().strip()=="1":
                if (p/"carrier").read_text().strip()=="1":wired.append((p.name,socket.if_nametoindex(p.name)))
        return wired[0] if len(wired)==1 else None
    except Exception:return None

def wired_carrier():return wired_identity() is not None

def base_detached(base,index):
    try:
        if socket.if_nametoindex(base)!=index:return False
        path=Path("/sys/class/net")/base/"master"
        try:os.lstat(path);return False
        except FileNotFoundError:return True
    except Exception:return False

def measurement_ownership(device,base,index,local_mac,wired,local_control=None):
    # Cable is a runtime safety precondition, not restoration ownership.
    cleanup=lambda *_:base_detached(base,index) and shared_released(device,base,index,local_mac)
    active=lambda:cleanup() and (local_control() is True if local_control is not None else wired_identity()==wired)
    return cleanup,active

def network_baseline():
    return tuple(canon(_query(*x)) for x in (("-4","rule","show"),("-6","rule","show"),
             ("-4","route","show","table","all"),("-6","route","show","table","all")))+(Path("/etc/resolv.conf").read_bytes(),)

def no_ip(base,index):
    try:
        rows=_query("address","show","dev",base)
        return len(rows)==1 and rows[0].get("ifindex")==index and rows[0].get("addr_info")==[]
    except Exception:return False

def go_readback(c,base,index,fixture,local_mac,owner):
    try:
        must(owner() and fixture.iface==base and socket.if_nametoindex(base)==index,"CalibrationGoNotVerified")
        q=subprocess.run(["/usr/sbin/iw","dev",base,"info"],capture_output=True,timeout=2,check=True).stdout
        must(re.search(rb"(?m)^\s*type P2P-GO\s*$",q) is not None,"CalibrationGoNotVerified")
        lines={}
        for line in c.request(b"STATUS").splitlines():
            k,sep,v=line.partition(b"=")
            if sep and k in (b"ssid",b"bssid",b"freq",b"wpa_state"):
                must(k not in lines,"CalibrationGoNotVerified");lines[k]=v
        must(lines[b"ssid"]==fixture.ssid and int(lines[b"freq"])==fixture.freq and
             lines[b"wpa_state"]==b"COMPLETED" and addr(lines[b"bssid"].decode())==addr(local_mac),"CalibrationGoNotVerified")
        return Peer(fixture.ssid,fixture.psk,fixture.device,addr(local_mac),fixture.freq)
    except Exception:return None

class L2:
    def __init__(self,guard,fixture=None,associated=None):
        self.guard=guard;self.fixture=fixture;self.associated=associated or (lambda:True)

def _station_state(c,expected):
    """Only the exact authorized client may join the ephemeral GO.
    No PSK or raw station table is emitted."""
    first=c.request(b"STA-FIRST")
    if first==b"":return False
    must(first.strip() not in (b"",b"FAIL"),"CalibrationObserverUnverified")
    rows=first.splitlines();actual=addr(rows[0].decode("ascii"))
    must(actual==addr(expected),"CalibrationForeignStation")
    following=c.request(b"STA-NEXT "+actual.encode())
    must(following==b"","CalibrationForeignStation")
    flags=[x for x in rows[1:] if x.startswith(b"flags=")]
    return len(flags)==1 and all(x in flags[0] for x in (b"[AUTH]",b"[ASSOC]",b"[AUTHORIZED]"))

@contextmanager
def l2_session(*,role,device,base,index,local_mac,peer,observer_ready,armed=False,allow_unwired_go=False,local_control=None):
    wired=wired_identity()
    must(armed is True and role in ("GO","client") and base_detached(base,index),"CalibrationWiredRequired")
    must(type(allow_unwired_go) is bool and (not allow_unwired_go or role=="GO"),"CalibrationUnarmed")
    if allow_unwired_go:
        must(callable(local_control) and local_control() is True,"CalibrationLocalControlRequired")
    else:must(wired is not None,"CalibrationWiredRequired")
    supp=PrivateSupplicant(armed=True,device=device,name=base,index=index,mac=local_mac)
    # Cleanup ownership is independent of the cable. Cable loss immediately
    # stops operation but must never prevent exact owned recovery.
    owner,operation_owner=measurement_ownership(device,base,index,local_mac,wired,local_control if allow_unwired_go else None)
    ipv6=BaseIpv6(base,index,armed=True,owned=owner)
    must(ipv6.set_down() and no_ip(base,index),"CalibrationBaseHasAddress")
    directory=supp.dir
    journal=lambda name,i,keys,values,target:write_ipv6(directory,name,i,keys,values,target)
    # Separate, expressly authorized measurement risk gate. Production
    # caller never supplies this flag and still requires hardware certificate.
    with no_forwarding(directory,ipv6) as fwd:
        with guarded_ipv6(armed=True,same_base_proven=False,_calibration_measurement=True,
             iface=base,index=index,owner=ipv6.same,down=ipv6.down,read=ipv6.read,write=ipv6.write,
             register_watchdog=journal,read_host_baseline=network_baseline) as v6:
            state=Observations(index,base.encode("ascii"))
            observer=Observer(state,armed=True,isolated_owner=lambda:socket.if_nametoindex(base)==index,
                 deadline=supp.deadline,host_measurement=True)
            observer.start()
            try:
                must(observer_ready() is True and operation_owner(),"CalibrationObserverUnverified")
                path=supp.start()
                names=_match_control_paths(path.parent,base)
                clients=directory/"clients";clients.mkdir(mode=0o700,exist_ok=False)
                alive=lambda:supp.guard() and operation_owner() and fwd() and v6() and state.clean() and no_ip(base,index)
                with ExitStack() as stack:
                    ctrl=[stack.enter_context(PrivateWpaControl(armed=True,server_path=path.parent/name,client_dir=clients,
                           expected_pid=supp.proc.pid,lease=LeaseView(alive))) for name in (base,)+tuple(n for n in names if n!=base)]
                    must(configure_private_controls(ctrl,armed=True,owner=alive),"PrivateConfigUnverified")
                    c=Combined(ctrl,supp)
                    must(c.request(b"P2P_SET cross_connect 0").strip()==b"OK","CalibrationCrossConnect")
                    if role=="client":
                        go=targeted_bss(c,ssid=peer.ssid,bssid=peer.go_bssid,offered_mac=peer.go_device,
                              freq=peer.freq,owner_guard=alive,allow_directed_scan=True)
                        must(go==peer.go_device,"CalibrationForeignGo")
                        verify=lambda group,p:verify_live_group(c,base,index,p,owner=alive,group=group,role="client",deadline=supp.deadline)
                        with join(c,peer,armed=True,owner_guard=alive,verify_group=verify,verify_clean=supp.cleanup_verified,
                                  timeout=min(20,max(1,supp.deadline-time.monotonic()-12))) as group:
                            guard=lambda:alive() and verify(group,peer) is True
                            must(guard(),"CalibrationGroupUnverified")
                            yield L2(guard)
                    else:
                        expected=peer # only authorized client's original MAC
                        must(c.request(b"LIST_NETWORKS").strip()==b"network id / ssid / bssid / flags","ForeignNetworks")
                        must(c.request(b"P2P_GROUP_ADD freq=2412").strip()==b"OK","CalibrationGoStart")
                        end=min(time.monotonic()+12,supp.deadline-15)
                        fixture=None
                        while time.monotonic()<end:
                            must(alive(),"CalibrationObserverUnverified")
                            raw=c.event(end)
                            if raw is None:break
                            if group_event(raw):
                                parsed=parse_go_event(raw,2412);raw=None
                                fixture=go_readback(c,base,index,parsed,local_mac,alive);parsed=None
                                break
                        must(fixture is not None,"CalibrationGoNotVerified")
                        def guard():
                            return alive() and _station_state(c,expected) in (True,False)
                        try:yield L2(guard,fixture,lambda:_station_state(c,expected))
                        finally:
                            if alive():c.request(b"P2P_GROUP_REMOVE "+base.encode())
            finally:
                # Observer stops before own base cleanup generates expected
                # control events; independent parent observer also reports.
                observed=observer.finish()
                cleaned=supp.stop() and supp.cleanup_verified() and ipv6.set_down() and ipv6.restore_managed_type(calibration_go=role=="GO")
                must(cleaned and observed,"CalibrationCleanupUnverified")
