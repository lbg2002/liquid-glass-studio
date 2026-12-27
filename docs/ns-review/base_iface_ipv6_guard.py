"""Experimental single existing P2P group netdev IPv6 guard, NOT enabled.

Only valid if an independently owned supplicant is proved to use the exact
already-existing physical base interface as a true nl80211 P2P client, never
creating another data netdev. This cannot protect the host if a new UP group
interface can appear, and must not be used to bypass that prerequisite.
No global IPv6 settings touched; sole interface must be DOWN, exclusive,
unchanged ifindex and separately authorized before actual mutation.
"""
from contextlib import contextmanager
import re

class Blocked(RuntimeError):pass

def must(ok,code):
    if not ok:raise Blocked(code)

# Only allowlisted two exact per-interface sysctls (not default/all).
KEYS=("accept_ra","disable_ipv6")
TARGET=(0,1)

@contextmanager
def guarded_ipv6(*,armed=False,same_base_proven=False,iface,index,
                 owner,down,read,write,register_watchdog,read_host_baseline,_calibration_measurement=False):
    """Backend is injected for offline contract tests; real host access and
    independent stop-post restoration must be separately audited/authorized.
    Precondition same_base_proven cannot be supplied by a mere assumption
    that p2p_no_group_iface is honored by the driver/build.
    """
    # Only separate L2 measurement entry may expressly accept uncertainty;
    # production session still requires a real independent certificate.
    must(armed is True and (same_base_proven is True or _calibration_measurement is True),"SingleBaseNotAuthorizedOrProven")
    must(type(iface) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",iface) and
         iface not in ("all","default","lo") and type(index) is int and index>1,"InterfaceInvalid")
    must(owner(iface,index) is True and down(iface,index) is True,"BaseNotDownOwned")
    before=tuple(read(iface,key) for key in KEYS)
    must(type(before[0]) is int and before[0] in (0,1,2) and type(before[1]) is int and before[1] in (0,1),"Ipv6StateUnknown")
    baseline=read_host_baseline()
    must(register_watchdog(iface,index,KEYS,before,TARGET) is True,"WatchdogMissing")
    done=[]
    def still_isolated():
        try:return owner(iface,index) is True and tuple(read(iface,key) for key in KEYS)==TARGET and read_host_baseline()==baseline
        except Exception:return False
    try:
        for key,orig,value in zip(KEYS,before,TARGET):
            must(owner(iface,index) is True and down(iface,index) is True,"BaseNotDownOwned")
            done.append((key,orig,value))
            must(write(iface,key,value) is True and read(iface,key)==value,"Ipv6GuardFailed")
        must(still_isolated(),"HostIpv6Changed")
        yield still_isolated
    finally:
        restored=True
        for key,orig,value in reversed(done):
            try:
                # Never overwrite a foreign changed value or replacement
                # interface. The separate watchdog owns recovery evidence.
                if owner(iface,index) is not True or down(iface,index) is not True:
                    restored=False;continue
                current=read(iface,key)
                if current==orig:continue
                if current!=value or write(iface,key,orig) is not True or read(iface,key)!=orig:
                    restored=False
            except Exception:restored=False
        must(restored,"Ipv6RestoreUnverified")
