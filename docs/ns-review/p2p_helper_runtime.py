"""Actual fixed root helper protocol. Never logs or prints private parameters.
Installation, local approval and independently verified unit are mandatory.
The default developer preflight does not call this entry.
"""
import ipaddress
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import time

from p2p_helper_ipc import Channel,Blocked,must,parse_prepare,parse_join,error_frame
from private_supplicant_owner import supervised_deadline,system_bus,root_owner,prop,shared_released
from p2p_owner_plan import write_owner,read_owner
from p2p_hardware_certification import verify_certificate,hardware_identity
from p2p_process_hardening import protect_current_process
from p2p_cleanup_budget import budget
from p2p_runtime_artifacts import remove_verified
from base_iface_ipv6_state import BaseIpv6,read_plan as read_ipv6,restore_plan
from helper_cleanup import read_plan as read_ip,cleanup_owned
from p2p_calibration_ipv4 import read_plan as read_forward,restore as restore_forward,BaseForwarding
from same_base_helper_session import session

def _local_uid(uid):
    if type(uid) is not int or uid<=0:return False
    try:
        result=subprocess.run(["/usr/bin/loginctl","list-sessions","--no-legend","--no-pager"],
                     check=True,capture_output=True,text=True,timeout=3)
        for row in result.stdout.splitlines():
            cols=row.split()
            if len(cols)<2 or cols[1]!=str(uid):continue
            s=subprocess.run(["/usr/bin/loginctl","show-session",cols[0],"-p","Active","-p","Remote","-p","Seat","-p","Type"],
                      check=True,capture_output=True,text=True,timeout=3)
            props=dict(x.split("=",1) for x in s.stdout.splitlines() if "=" in x)
            if props.get("Active")=="yes" and props.get("Remote")=="no" and props.get("Seat")=="seat0" and props.get("Type") in ("wayland","x11"):return True
    except Exception:pass
    return False

def _device_managed(prep,managed):
    try:
        b,g,v=system_bus();nm="org.freedesktop.NetworkManager";own=root_owner(b,g,v,nm);dev=nm+".Device"
        path=prep["device"];name=prep["base"]
        actual=prop(b,g,v,own,path,dev,"Managed")
        state=prop(b,g,v,own,path,dev,"State")
        if managed:
            paths=prop(b,g,v,own,"/org/freedesktop/NetworkManager",nm,"Devices")
            candidates=[x for x in paths if prop(b,g,v,own,x,dev,"DeviceType")==2 and
                         prop(b,g,v,own,x,dev,"Managed") is True and prop(b,g,v,own,x,dev,"State")==100]
            must(candidates==[path],"DeviceNotUnique")
        return (actual is managed and state==(100 if managed else 10) and
            prop(b,g,v,own,path,dev,"DeviceType")==2 and prop(b,g,v,own,path,dev,"Interface")==name and
            socket.if_nametoindex(name)==prep["index"] and
            (Path("/sys/class/net")/name/"address").read_text().strip().upper()==prep["local_mac"])
    except Exception:return False

def _source_gate():
    try:
        r=subprocess.run(["/usr/sbin/wpa_supplicant","-v"],capture_output=True,text=True,timeout=2,check=True)
        return bool(re.search(r"(?m)^wpa_supplicant v2\.11\s*$",r.stdout))
    except Exception:return False

def _recv(channel,deadline):
    data,fd=channel.recv(deadline)
    if fd is not None:
        os.close(fd);raise Blocked("UnexpectedFd")
    return data

def serve(channel_factory=Channel,session_factory=session,_sock=None):
    # The fixed launcher has already verified every root-owned dependency.
    if _sock is None:must(protect_current_process() is True,"ProcessHardeningFailed")
    directory,deadline=supervised_deadline()
    must(_source_gate(),"SupplicantVersionUnverified")
    channel=channel_factory(socket.socket(fileno=os.dup(0)) if _sock is None else _sock)
    try:
        sender_pid,uid,gid=channel.peercred()
        must(_local_uid(uid),"LocalOwnerRequired")
        channel.verify_sender=lambda p,u,g:(p,u,g)==(sender_pid,uid,gid)
        initial=_recv(channel,min(time.monotonic()+8,deadline))
        must(initial.startswith(b"P"),"PrepareRequired")
        prep=parse_prepare(initial[1:])
        must(_device_managed(prep,True),"InitialDeviceUnverified")
        same_base_certified=verify_certificate(prep["base"])
        must(same_base_certified is True,"HardwareCertificationMissing")
        write_owner(directory,prep|{"hardware_identity":hardware_identity(prep["base"])})
        channel.send(b"R"+struct.pack("!d",deadline))
        # Only read-only ownership probes before JOIN. Parent must separately
        # checkpoint and unmanage the exact selected device.
        while True:
            frame=_recv(channel,deadline-30)
            if frame==b"Q":return 0
            if frame==b"C":
                released=shared_released(prep["device"],prep["base"],prep["index"],prep["local_mac"])
                channel.send(b"Y" if released else b"N")
                continue
            must(frame.startswith(b"J"),"JoinRequired")
            must(shared_released(prep["device"],prep["base"],prep["index"],prep["local_mac"]),"SharedOwnershipNotReleased")
            peer=parse_join(frame[1:]);frame=None
            must(prep["local_mac"] not in (peer["ap_bssid"],peer["offered_mac"]),"PeerIdentityConflict")
            # Source-backed mode must still demonstrate actual same-base
            # P2P client and role before the backend creates IP/socket data.
            with session_factory(armed=True,same_base_runtime_certified=same_base_certified,
                    device=prep["device"],base=prep["base"],index=prep["index"],local_mac=prep["local_mac"],**peer) as connect:
                peer=None
                host,port=connect.endpoint
                channel.send(b"L"+ipaddress.IPv4Address(host).packed+struct.pack("!H",port))
                while time.monotonic()<deadline-4:
                    cmd=_recv(channel,min(time.monotonic()+10,deadline-3))
                    if cmd==b"Q":break
                    if cmd==b"V":
                        channel.send(b"Y" if connect.guard() is True else b"N")
                        continue
                    must(cmd==b"S","InvalidCommand")
                    sock=connect()
                    try:channel.send(b"F"+ipaddress.IPv4Address(host).packed+struct.pack("!H",port),sock.fileno())
                    finally:sock.close()
            channel.send(b"D")
            return 0
    except Exception as exc:
        # Fixed result only; underlying process/driver error may contain raw
        # configuration or credentials and is never printed or returned.
        try:channel.send(error_frame(exc))
        except Exception:pass
        return 2
    finally:channel.close()

def _present(path):
    try:os.lstat(path);return True
    except FileNotFoundError:return False

def cleanup():
    # All root readback/mutation commands share one bounded cleanup budget.
    # The systemd 20s stop-post limit is a final independent bound; failure
    # or an exhausted budget never counts as restoration.
    try:
        with budget(17):result=_cleanup()
    except Exception:result=2
    # A fixed root-authenticated journal outcome survives parent death and
    # transient unit garbage collection. No values/paths or credentials.
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as receipt:
            receipt.settimeout(.25)
            receipt.connect("/run/systemd/journal/socket")
            receipt.send(b"SYSLOG_IDENTIFIER=liquidsend-native-p2p\nMESSAGE="+
                (b"OWNED_CLEANUP_VERIFIED" if result==0 else b"OWNED_CLEANUP_UNVERIFIED"))
    except OSError:pass
    return result

def _cleanup():
    """Independent ExecStopPost. Runs even if main timed out or SIGKILLed.
    Root-owned plan and exact device ownership are re-verified; no guessed
    cleanup of reused interface names, global rules, or foreign files.
    """
    directory,_=supervised_deadline(cleanup=True)
    if not _present(directory/"owned-base-plan.json"):
        return 0 if not _present(directory/"owned-ip-plan.json") and not _present(directory/"owned-ipv6-plan.json") and not _present(directory/"owned-l2-ipv4-plan.json") and remove_verified(directory,armed=True) else 2
    p=read_owner(directory)
    no_ip=not _present(directory/"owned-ip-plan.json")
    no_v6=not _present(directory/"owned-ipv6-plan.json")
    no_forward=not _present(directory/"owned-l2-ipv4-plan.json")
    if not no_forward and p.get("calibration_role") not in ("GO","client"):return 2
    if no_ip and no_v6 and no_forward and _device_managed(p,True):return 0 if remove_verified(directory,p["base"],armed=True) else 2
    # A failed driver can alter the temporary MAC. Cleanup authenticates
    # immutable exact device/ifindex/PHY certification + NM ownership, not
    # the mutable MAC; restore only the original address from root-owned plan.
    def scope_ok():
        if p.get("calibration_role") is None:return True
        from p2p_l2_measurement import base_detached
        return base_detached(p["base"],p["index"])
    owner=lambda *_:scope_ok() and hardware_identity(p["base"])==p["hardware_identity"] and shared_released(p["device"],p["base"],p["index"],p["local_mac"],require_mac=False)
    if not owner():return 2
    ip_ok=no_ip
    if not no_ip:
        plan=read_ip(directory)
        if (plan.iface,plan.index)!=(p["base"],p["index"]):return 2
        ip_ok=cleanup_owned(plan,armed=True,watchdog_ownership=lambda _:owner(),link_owned=lambda _:owner())
    ipv6=BaseIpv6(p["base"],p["index"],armed=True,owned=owner)
    if not ipv6.set_down() or not ipv6.restore_managed_type(calibration_go=p.get("calibration_role")=="GO") or not ipv6.restore_known_mac(p["local_mac"]):return 2
    v6_ok=no_v6
    if not no_v6:
        plan=read_ipv6(directory)
        if plan[:2]!=(p["base"],p["index"]):return 2
        try:v6_ok=restore_plan(plan,armed=True,owned=ipv6.same,down=ipv6.down,write=ipv6.write,read=ipv6.read)
        except Exception:v6_ok=False
    fwd_ok=no_forward
    if not no_forward:
        try:fwd_ok=restore_forward(read_forward(directory),ipv6,BaseForwarding(ipv6))
        except Exception:fwd_ok=False
    return 0 if ip_ok and v6_ok and fwd_ok and owner() and remove_verified(directory,p["base"],armed=True) else 2
