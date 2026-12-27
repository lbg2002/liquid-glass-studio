"""Exact root-helper backend for ScopedIp, not a general ip command executor.
Only a separately armed owned group + durable watchdog can use it. The host
RPDB rule is an explicit scoped mutation requiring approval. No IPv6/default
route/DNS changes are ever made by this class; any foreign baseline deviation
fails. Importing does no I/O.
"""
import ipaddress
import copy
import json
import socket
import subprocess
from pathlib import Path
from p2p_cleanup_budget import remaining
from p2p_scoped_ip import ScopedIp,Blocked,need,TABLE,PRIORITY

IP="/usr/sbin/ip"


def _query(*args):
    try:
        r=subprocess.run([IP,"-N","-j",*args],check=True,capture_output=True,
                         timeout=remaining(2),env={"PATH":"/usr/bin:/usr/sbin","LC_ALL":"C"})
        need(len(r.stdout)<=1024*1024,'ReadbackTooLarge')
        rows=json.loads(r.stdout)
        need(type(rows) is list and all(type(x) is dict for x in rows),'ReadbackShape')
        return rows
    except Exception:raise Blocked('ReadbackUnavailable') from None

def _apply(args):
    # Only called by exact vector whitelist on a valid session.
    try:
        return subprocess.run([IP,"-4",*args],stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=remaining(2),
            env={"PATH":"/usr/bin:/usr/sbin","LC_ALL":"C"}).returncode==0
    except Exception:return False

def canon(rows):
    # Ignore changing cache/expiry counters but not route flags/fields.
    return sorted(json.dumps({k:v for k,v in x.items() if k not in ('expires','cache','used','lastuse')},
                  sort_keys=True,separators=(',',':')) for x in rows)

def table(row):
    return str(row.get('table','254'))

def host_prefix(x,host):
    try:return ipaddress.IPv4Network(x,strict=False)==ipaddress.IPv4Network(host+'/32')
    except (TypeError,ValueError):return False


class ExactIp:
    def __init__(self,plan,*,armed=False,owner_guard,cleanup_registered,
                 _q=_query,_act=_apply,_idx=socket.if_nametoindex,
                 _dns=lambda:Path('/etc/resolv.conf').read_bytes()):
        need(armed is True and type(plan) is ScopedIp and owner_guard() is True,
             'IpPreflight')
        self.plan,self.q,self.act,self.idx,self.dns=plan,_q,_act,_idx,_dns
        self.owner_guard,self.cleanup_registered=owner_guard,cleanup_registered
        self.created=set()
        need(self.link_same(),'IpInterfaceChanged')
        self.baseline=copy.deepcopy(self.snapshot())
        need(self.no_collision(self.baseline),'IpConflict')

    def link_same(self):
        try:return self.idx(self.plan.iface)==self.plan.index
        except Exception:return False

    def snapshot(self):
        return (self.q('-4','rule','show'),self.q('-4','route','show','table','all'),
                self.q('-4','address','show'),self.q('-6','rule','show'),
                self.q('-6','route','show','table','all'),self.dns())

    def ours_rule(self,x):
        # Numeric -N may use numeric string or int. Any selector beyond exact
        # iface+host and neutral src is rejected; no wildcard/default.
        return (x.get('priority')==PRIORITY and table(x)==str(TABLE) and
                x.get('oif')==self.plan.iface and host_prefix(x.get('dst'),self.plan.lease.host)
                and x.get('src','all') in ('all','0.0.0.0/0') and x.get('srclen',0)==0 and x.get('dstlen',32)==32 and
                x.get('action','to_tbl') in ('to_tbl','lookup') and
                set(x).issubset({'priority','table','oif','dst','src','action','protocol','srclen','dstlen'}))

    def ours_host_route(self,x):
        p=self.plan
        return (table(x)==str(TABLE) and x.get('dev')==p.iface and
                host_prefix(x.get('dst'),p.lease.host) and x.get('prefsrc')==p.lease.local and
                x.get('scope') in ('link',253,'253') and x.get('type','unicast') in ('unicast',1,'1')
                and 'gateway' not in x and 'nexthops' not in x)

    def ours_local_route(self,x):
        p=self.plan
        return (table(x) in ('255','local') and x.get('dev')==p.iface and
                host_prefix(x.get('dst'),p.lease.local) and x.get('type') in ('local',2,'2') and
                x.get('scope') in ('host',254,'254') and 'gateway' not in x and 'nexthops' not in x)

    def group_addr(self,rows):
        return [a for x in rows if x.get('ifindex')==self.plan.index
                and x.get('ifname')==self.plan.iface for a in x.get('addr_info',[])]

    def ours_addr(self,a):
        return a.get('family')=='inet' and a.get('local')==self.plan.lease.local and a.get('prefixlen')==32

    def no_collision(self,s):
        rules,routes,addr,*_=s
        return (self.link_same() and not self.group_addr(addr) and
                not any(x.get('priority')==PRIORITY or table(x)==str(TABLE) for x in rules)
                and not any(table(x)==str(TABLE) or x.get('dev')==self.plan.iface for x in routes)
                and not any(a.get('local')==self.plan.lease.local for x in addr for a in x.get('addr_info',[])))

    def present(self,s,kind):
        if kind=='rule':return [x for x in s[0] if self.ours_rule(x)]
        if kind=='route':return [x for x in s[1] if self.ours_host_route(x)]
        return [x for x in self.group_addr(s[2]) if self.ours_addr(x)]

    def foreign_equal(self,s):
        base=self.baseline
        if canon([x for x in s[0] if not self.ours_rule(x)])!=canon(base[0]):return False
        if canon([x for x in s[1] if not(self.ours_host_route(x) or self.ours_local_route(x))])!=canon(base[1]):return False
        if not (canon(s[3])==canon(base[3]) and canon(s[4])==canon(base[4]) and s[5]==base[5]):return False
        # Every other local IPv4 address tuple must remain identical.
        def addresses(snapshot):
            return sorted((x.get('ifindex'),a.get('family'),str(a.get('local')),a.get('prefixlen'))
                         for x in snapshot[2] for a in x.get('addr_info',[])
                         if not (x.get('ifindex')==self.plan.index and self.ours_addr(a)))
        return addresses(s)==addresses(base)

    def preflight(self,p):
        try:return p is self.plan and self.owner_guard() is True and self.no_collision(self.snapshot()) and self.foreign_equal(self.snapshot())
        except Exception:return False

    def mutate(self,command):
        """Only six exact argv vectors are accepted. Adds require live owner;
        delete accepts only exact journaled resources. On uncertain reply,
        read back and mark observed ownership for watchdog/cleanup."""
        p=self.plan
        allowed={p.addr:'addr',p.route:'route',p.rule:'rule'}
        deletions={p.delete(k):(k,v) for k,v in allowed.items()}
        try:
            need(self.cleanup_registered(p) is True,'WatchdogMissing')
            if command in allowed:
                kind=allowed[command]
                need(self.link_same() and self.owner_guard() is True and self.foreign_equal(self.snapshot()),'OwnerLost')
                need(not self.present(self.snapshot(),kind),'IpConflict')
                # Record before syscall for a timed out reply. Independent
                # watchdog has the same immutable plan and baseline.
                self.created.add(command)
                success=self.act(command)
                return success is True and len(self.present(self.snapshot(),kind))==1
            if command not in deletions:return False
            original,kind=deletions[command]
            if original not in self.created:return True
            rows=self.present(self.snapshot(),kind)
            if not rows:return True
            need(len(rows)==1,'CleanupConflict')
            if kind!='rule':need(self.link_same(),'IpInterfaceChanged')
            # If interface was destroyed, exact stale rule still belongs to
            # our session only because baseline priority absent and this exact
            # selector is tied to the registered journal. Never flush.
            success=self.act(command)
            return success is True and not self.present(self.snapshot(),kind)
        except Exception:return False

    def verify(self,p):
        try:
            if p is not self.plan or not self.link_same() or self.owner_guard() is not True:return False
            s=self.snapshot()
            if not self.foreign_equal(s) or not all(len(self.present(s,x))==1 for x in ('rule','route','addr')):return False
            r=self.q('-4','route','get',p.lease.host,'from',p.lease.local,'oif',p.iface)
            return (len(r)==1 and table(r[0])==str(TABLE) and r[0].get('dev')==p.iface
                    and r[0].get('dst')==p.lease.host and r[0].get('from')==p.lease.local
                    and 'gateway' not in r[0] and 'nexthops' not in r[0])
        except Exception:return False

    def cleaned(self,p):
        try:
            s=self.snapshot()
            return p is self.plan and self.foreign_equal(s) and not any(self.present(s,k) for k in ('rule','route','addr')) and not any(self.ours_local_route(x) for x in s[1])
        except Exception:return False
