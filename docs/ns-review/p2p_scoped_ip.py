"""Bounded DHCP + exact host-route transaction for a separately authorized,
already-owned P2P group-client. Import does no I/O. No resolver/default changes.
Must execute in local supervisor with independent death cleanup; no direct
system calls provided for route mutation (inject privileged exact command API).
"""
import ipaddress
import os
import re
import stat
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from contextlib import contextmanager

TABLE=31901
PRIORITY=30000
class Blocked(RuntimeError):pass

def need(ok,code):
    if not ok:raise Blocked(code)

@dataclass(frozen=True,repr=False)
class Lease:
    local:str
    host:str
    prefix:int
    deadline:float

def decode(raw,*,now=time.monotonic,minimum_seconds=90,expected_host=None,allow_gateway_candidate=False):
    need(type(raw) is bytes and len(raw)==20,'LeaseShape')
    try:
        a,m,g,s,l=struct.unpack('!4s4s4s4sI',raw)
        ip,mask,gw,server=map(ipaddress.IPv4Address,(a,m,g,s))
        local=ipaddress.IPv4Interface(f"{ip}/{mask}")
    except ValueError:raise Blocked('LeaseAddress') from None
    net=local.network
    need(16<=net.prefixlen<=30 and any(net.subnet_of(ipaddress.IPv4Network(x)) for x in
         ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")),'LeaseRange')
    need(gw in net and gw==server and gw not in (ip,net.network_address,net.broadcast_address)
         and ip not in (net.network_address,net.broadcast_address),'LeaseGateway')
    need(l>=minimum_seconds,'LeaseDuration')
    need(expected_host is not None or allow_gateway_candidate is True,'LeaseCandidateUnauthorized')
    if expected_host is not None:need(str(gw)==str(expected_host),'LeasePeerMismatch')
    return Lease(str(ip),str(gw),net.prefixlen,now()+min(l,120))

def exact_iface(name,ifindex):
    need(type(name) is str and bool(re.fullmatch(r'[A-Za-z0-9_.-]{1,15}',name)) and name!='lo'
         and type(ifindex) is int and ifindex>1,'Interface')

def acquire_dhcp(*,iface,ifindex,armed=False,owner_guard,hook,expected_host=None,
                 allow_gateway_candidate=False,_run=subprocess.Popen):
    """One BusyBox udhcpc run. Requires private root-owned pinned hook; the
    parent must verify hook hash, process/capability ownership and group identity.
    No default script, lease file, hostname or DNS request. No log output."""
    need(armed is True and owner_guard() is True,'Unarmed')
    exact_iface(iface,ifindex)
    need(expected_host is not None or allow_gateway_candidate is True,'LeaseCandidateUnauthorized')
    path=Path(hook)
    try:
        st=path.lstat()
        need(path.is_absolute() and stat.S_ISREG(st.st_mode) and st.st_uid==0 and
             st.st_mode&0o022==0 and path.resolve()==path and st.st_mode&0o111,'HookUnsafe')
    except OSError:raise Blocked('HookUnsafe') from None
    rd,wr=os.pipe();child=None
    try:
        need(owner_guard() is True,'OwnerLost')
        env={"PATH":"/usr/bin:/usr/sbin","LC_ALL":"C","NS01_DHCP_FD":str(wr),
             "NS01_DHCP_IFACE":iface,"NS01_DHCP_INDEX":str(ifindex)}
        child=_run(["/usr/bin/busybox","udhcpc","-f","-q","-n","-t","3","-T","2",
                    "-i",iface,"-s",str(path),"-o","-O","subnet","-O","router",
                    "-O","lease","-O","serverid"],env=env,stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(wr,),close_fds=True)
        os.close(wr);wr=None
        end=time.monotonic()+10
        while child.poll() is None and time.monotonic()<end:
            need(owner_guard() is True,'OwnerLost')
            time.sleep(.1)
        need(child.poll()==0 and owner_guard() is True,'DhcpTimeout')
        os.set_blocking(rd,False)
        raw=os.read(rd,41)
        return decode(raw,expected_host=expected_host,allow_gateway_candidate=allow_gateway_candidate)
    finally:
        if child is not None and child.poll() is None:
            child.kill();child.wait(timeout=2)
        if wr is not None:os.close(wr)
        os.close(rd)


class ScopedIp:
    """Plan only; a narrow privileged API must authenticate exact ownership and
    accept these immutable argv vectors, not arbitrary commands. In host ns one
    RPDB rule is added, only under separate authorization. No main or DNS mutation."""
    def __init__(self,iface,index,lease):
        exact_iface(iface,index);need(type(lease) is Lease,'LeaseShape')
        self.iface,self.index,self.lease=iface,index,lease
        l,g=lease.local,lease.host
        self.addr=('address','add',l+'/32','dev',iface,'noprefixroute')
        self.route=('route','add',g+'/32','dev',iface,'src',l,'scope','link','table',str(TABLE))
        self.rule=('rule','add','priority',str(PRIORITY),'oif',iface,'to',g+'/32','table',str(TABLE))

    @staticmethod
    def delete(args):
        return (args[0],'del',*args[2:])

    @contextmanager
    def activate(self,*,armed=False,owner_guard,preflight,mutate,verify,cleaned,watchdog,
                 now=time.monotonic):
        """preflight verifies no same local address, no group IP, rule/table
        unused, DNS/main-route baselines. watchdog MUST independently persist
        scoped exact cleanup then arm before any mutation (parent death too).
        verify/cleaned use fresh netlink read, exact current ifindex/rule/route."""
        need(armed is True and owner_guard() is True and now()<self.lease.deadline and
             preflight(self) is True,'IpPreflight')
        actions=(self.addr,self.route,self.rule)
        need(watchdog(self,tuple(map(self.delete,reversed(actions)))) is True,'WatchdogMissing')
        made=[]
        def guard():
            try:return owner_guard() is True and now()<self.lease.deadline and verify(self) is True
            except Exception:return False
        try:
            for action in actions:
                need(owner_guard() is True and now()<self.lease.deadline,'OwnerLost')
                # A lost RPC response may still have changed state. The
                # independent watchdog must identify only this exact resource.
                made.append(action)
                need(mutate(action) is True,'IpMutationFailed')
            need(guard(),'IpRouteVerify')
            yield guard
        finally:
            # only exact resources; mutator verifies current UID/index/object
            # and may refuse if lost; watchdog then owns cleanup validation.
            for action in reversed(made):
                try:mutate(self.delete(action))
                except Exception:pass
            need(cleaned(self) is True,'IpCleanupUnverified')
