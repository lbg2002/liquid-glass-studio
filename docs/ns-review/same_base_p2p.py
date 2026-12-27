"""Source-backed existing group netdev policy for stock wpa_supplicant 2.11.
No live activation at import. Private authenticated ctrl sockets only.
"""
from pathlib import Path
import re
import socket
import subprocess
import time

class Blocked(RuntimeError):pass
def must(ok,code):
    if not ok:raise Blocked(code)

def configure_private_controls(controls,*,armed=False,owner):
    """Apply and read back on every exact owned base/management socket,
    before directed BSS scan or any group attempt. Never shared daemon.
    """
    must(armed is True and owner() is True and 1<=len(controls)<=2,"PrivateControlUnarmed")
    for ctrl in controls:
        must(owner() is True,"OwnerLost")
        for key,value in ((b"update_config",b"0"),(b"p2p_no_group_iface",b"1"),(b"p2p_device_random_mac_addr",b"0"),(b"p2p_interface_random_mac_addr",b"0")):
            must(ctrl.request(b"SET "+key+b" "+value).strip()==b"OK","PrivateConfigRejected")
            must(ctrl.request(b"GET "+key).strip()==value,"PrivateConfigUnverified")
    return True

def validate_group_snapshot(*,base,index,group,role,actual_type,actual_index,
                            ssid,bssid,freq,expected_ssid,expected_bssid,expected_freq,phy_data_ifaces):
    """Never count mere ordinary STA association as P2P. No diagnostics use
    raw network addresses or SSID. Exact already existing data interface only.
    """
    must(group==base and role=="client" and actual_type=="P2P-client" and actual_index==index,
         "NotSameBaseP2pClient")
    must(phy_data_ifaces==[base],"UnexpectedGroupDataInterface")
    must(ssid==expected_ssid and bssid.casefold()==expected_bssid.casefold() and freq==expected_freq,
         "GroupIdentityMismatch")
    return True

def verify_live_group(ctrl,base,index,peer,*,owner,group,role,deadline):
    """Bounded actual read-only probe for a separately authorized helper after
    GroupStarted. Source-backed same-base type, exact peer and no new data
    netdev. STATUS and iw output parsed only in private memory.
    """
    must(owner() is True and time.monotonic()<deadline,"OwnerLost")
    must(bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",base)) and group==base and role=="client","NotSameBaseP2pClient")
    try:
        phy=(Path("/sys/class/net")/base/"phy80211").resolve(strict=True)
        rows=[]
        for dev in Path("/sys/class/net").iterdir():
            p=dev/"phy80211"
            if (p.is_symlink() or p.exists()) and p.resolve(strict=True)==phy:rows.append(dev.name)
        result=subprocess.run(["/usr/sbin/iw","dev",base,"info"],capture_output=True,timeout=2,check=True)
        type_match=re.search(rb"(?m)^\s*type (\S+)\s*$",result.stdout)
        actual_type=type_match[1].decode("ascii") if type_match else "unknown"
        status=ctrl.request(b"STATUS")
        must(type(status) is bytes and len(status)<=8192,"GroupStatusInvalid")
        fields={}
        for line in status.splitlines():
            key,sep,val=line.partition(b"=")
            if sep and key in (b"ssid",b"bssid",b"freq",b"wpa_state"):
                must(key not in fields,"GroupStatusInvalid")
                fields[key]=val
        must(fields.get(b"wpa_state")==b"COMPLETED","GroupNotCompleted")
        return validate_group_snapshot(base=base,index=index,group=group,role=role,
            actual_type=actual_type,actual_index=socket.if_nametoindex(base),ssid=fields[b"ssid"],
            bssid=fields[b"bssid"].decode("ascii"),freq=int(fields[b"freq"]),
            expected_ssid=peer.ssid,expected_bssid=peer.go_bssid,expected_freq=peer.freq,
            phy_data_ifaces=sorted(rows))
    except Blocked:raise
    except Exception:raise Blocked("GroupStatusInvalid") from None
