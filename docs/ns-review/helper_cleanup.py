"""Root local watchdog manifest: exact ephemeral group addresses/route rule,
never credentials. Write only to already-created private root RuntimeDirectory.
No broad deletes, no generic command executor, no execution on import.
"""
import json
import os
import re
import stat
import socket
import ipaddress
from pathlib import Path
from p2p_scoped_ip import ScopedIp,Lease,Blocked,need,TABLE,PRIORITY
from p2p_ip_mutator import ExactIp,_query,_apply,table

FILE='owned-ip-plan.json'


def _dir_fd(directory,*,uid=0,run_root=Path('/run')):
    p=Path(directory)
    need(p.is_absolute() and p.resolve()==p and p.parent==run_root and bool(re.fullmatch(r'liquidsend-p2p-[0-9a-f]{32}',p.name)),'ManifestDirectory')
    fd=os.open(p,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    st=os.fstat(fd)
    if st.st_uid!=uid or stat.S_IMODE(st.st_mode)!=0o700:
        os.close(fd);raise Blocked('ManifestDirectory')
    return fd


def _validate(obj):
    need(type(obj) is dict and set(obj)=={'version','iface','ifindex','local','host','prefix','table','priority'}
         and obj['version']==1 and obj['table']==TABLE and obj['priority']==PRIORITY,'ManifestShape')
    try:
        l=ipaddress.IPv4Interface(f"{obj['local']}/{obj['prefix']}")
        g=ipaddress.IPv4Address(obj['host'])
        net=l.network
        need(type(obj['prefix']) is int and 16<=net.prefixlen<=30 and any(
             net.subnet_of(ipaddress.IPv4Network(x)) for x in ("10.0.0.0/8","172.16.0.0/12",
            "192.168.0.0/16","169.254.0.0/16")) and g in net and
             g not in (l.ip,net.network_address,net.broadcast_address),'ManifestAddress')
        return ScopedIp(obj['iface'],obj['ifindex'],Lease(str(l.ip),str(g),l.network.prefixlen,0))
    except (ValueError,TypeError):raise Blocked('ManifestAddress') from None


def write_plan(directory,plan,*,_uid=0,_run_root=Path('/run')):
    need(type(plan) is ScopedIp,'ManifestShape')
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    p=plan;l=p.lease
    raw=json.dumps({'version':1,'iface':p.iface,'ifindex':p.index,'local':l.local,
              'host':l.host,'prefix':l.prefix,'table':TABLE,'priority':PRIORITY},
              separators=(',',':')).encode()
    try:
        _validate(json.loads(raw))
        f=os.open(FILE,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            need(os.write(f,raw)==len(raw),'ManifestWrite')
            os.fsync(f)
        finally:os.close(f)
        os.fsync(fd);return True
    finally:os.close(fd)


def read_plan(directory,*,_uid=0,_run_root=Path('/run')):
    fd=_dir_fd(directory,uid=_uid,run_root=_run_root)
    try:
        f=os.open(FILE,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            st=os.fstat(f)
            need(stat.S_ISREG(st.st_mode) and st.st_uid==_uid and st.st_nlink==1 and
                 stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=1024,'ManifestFile')
            raw=os.read(f,1025);need(len(raw)==st.st_size,'ManifestFile')
            return _validate(json.loads(raw))
        finally:os.close(f)
    finally:os.close(fd)


def cleanup_owned(plan,*,armed=False,watchdog_ownership,link_owned,_q=_query,_act=_apply,
                  _idx=socket.if_nametoindex):
    """Only once watchdog has authenticated the stopped helper's private
    manifest. Exact rule priority was vacant before journaling. Existing
    interface must still be verified as owned; on reused names refuse.
    If group disappeared, only its exact stale rule may remain. Never delete
    foreign routes, addresses or rules; return verified absence, not success
    if cleanup failed or identity ambiguous. Baseline restore is supervisor's
    separate check."""
    try:
        need(armed is True and watchdog_ownership(plan) is True,'CleanupUnowned')
        # Reuse pure matchers, not constructor/preflight (resource now exists).
        x=object.__new__(ExactIp);x.plan=plan
        def state():
            return (_q('-4','rule','show'),_q('-4','route','show','table','all'),
                    _q('-4','address','show'))
        def same():
            try:return _idx(plan.iface)==plan.index
            except OSError:return None
        s=state();link=same()
        need(link is not False,'CleanupInterfaceReused')
        # If present, private supervisor must certify still-owned link.
        if link is True:need(link_owned(plan) is True,'CleanupInterfaceUnowned')
        candidates=[r for r in s[0] if r.get('priority')==PRIORITY]
        need(len(candidates)<=1 and all(x.ours_rule(r) for r in candidates),'CleanupRuleConflict')
        route_candidates=[r for r in s[1] if table(r)==str(TABLE)]
        need(len(route_candidates)<=1 and all(x.ours_host_route(r) for r in route_candidates),'CleanupRouteConflict')
        addr_candidates=[a for d in s[2] if d.get('ifname')==plan.iface and d.get('ifindex')==plan.index for a in d.get('addr_info',[])]
        need(len(addr_candidates)<=1 and all(x.ours_addr(a) for a in addr_candidates),'CleanupAddressConflict')
        if link is None:need(not route_candidates and not addr_candidates,'CleanupInterfaceGone')
        if candidates:need(_act(plan.delete(plan.rule)) is True,'CleanupRuleFailed')
        if route_candidates:
            need(same() is True and link_owned(plan) is True,'CleanupInterfaceUnowned')
            need(_act(plan.delete(plan.route)) is True,'CleanupRouteFailed')
        if addr_candidates:
            need(same() is True and link_owned(plan) is True,'CleanupInterfaceUnowned')
            need(_act(plan.delete(plan.addr)) is True,'CleanupAddressFailed')
        s=state()
        return (not any(r.get('priority')==PRIORITY for r in s[0])
            and not any(table(r)==str(TABLE) or x.ours_local_route(r) for r in s[1])
            and not any(x.ours_addr(a) for a in x.group_addr(s[2])))
    except Exception:return False
