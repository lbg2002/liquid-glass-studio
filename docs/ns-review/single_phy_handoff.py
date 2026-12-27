"""Experimental P2P single-PHY ownership handoff, disabled by default.

The parent must obtain new explicit local-owner authorization and supply a
privileged, independently supervised helper. This module never launches a
supplicant, edits profiles, or guesses a system device on import. The real
adapter uses the documented scoped NM checkpoint and Device.Managed property.
A helper must prove shared-daemon release and prove its own exit before the
controller requests restoration. It must be killed by its independent service
deadline *before* NetworkManager's own timed checkpoint rollback.
"""
from contextlib import contextmanager
import re
import time


class Blocked(RuntimeError):
    pass


def must(ok,code):
    if not ok:raise Blocked(code)


class NMHandoff:
    """Adapter on an existing private NM bus, only one preselected device."""
    def __init__(self,net,bus,device):
        must(bool(re.fullmatch(net.ROOT+r"/Devices/[0-9]+",device)),"DeviceInvalid")
        self.net,self.bus,self.device=net,bus,device
        self.p=bus.prop
    def snapshot(self):
        n=self.net
        must(self.p(self.device,n.DEV,"DeviceType")==2 and
             self.p(self.device,n.DEV,"Managed") is True and
             self.p(self.device,n.DEV,"State")==100 and
             not self.p(n.ROOT,n.NM,"Checkpoints"),"BaselineUnavailable")
        previous=self.p(self.device,n.DEV,"ActiveConnection")
        must(previous!="/","BaselineUnavailable")
        return self.p(previous,n.AC,"Uuid"),n._local_station_mac(self.bus,self.device),n._local_snapshot(self.bus)
    def checkpoint(self):
        n=self.net
        path,=self.bus.call(n.ROOT,n.NM,"CheckpointCreate",
                 self.bus.G.Variant("(aouu)",([self.device],150,0)),interactive=True)
        must(bool(re.fullmatch(n.ROOT+r"/Checkpoint/[0-9]+",path)),"CheckpointInvalid")
        return path
    def release(self,baseline):
        # Specific local interactive permission only; no arbitrary property
        # access, policy override, or system/global management changes.
        n=self.net;b=self.bus;V=b.G.Variant
        must(self.snapshot_live_matches(baseline),"BaselineChanged")
        flags=b.gio.DBusCallFlags.NO_AUTO_START|b.gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION
        b.b.call_sync(b.owner,self.device,"org.freedesktop.DBus.Properties","Set",
            V("(ssv)",(n.DEV,"Managed",V("b",False))),None,flags,15000,None)
    def snapshot_live_matches(self,baseline):
        n=self.net
        try:
            ac=self.p(self.device,n.DEV,"ActiveConnection")
            return (self.p(self.device,n.DEV,"Managed") is True and ac!="/" and
                    self.p(ac,n.AC,"Uuid")==baseline[0] and
                    n._local_station_mac(self.bus,self.device)==baseline[1] and n._local_snapshot(self.bus)==baseline[2])
        except Exception:return False
    def released(self):
        n=self.net
        return (self.p(self.device,n.DEV,"Managed") is False and
                self.p(self.device,n.DEV,"State")==10 and
                self.p(self.device,n.DEV,"ActiveConnection")=="/")
    def rollback(self,path):
        n=self.net
        result,=self.bus.call(n.ROOT,n.NM,"CheckpointRollback",self.bus.G.Variant("(o)",(path,)),interactive=True)
        return result.get(self.device)==0
    def restored(self,baseline):
        return self.snapshot_live_matches(baseline) and not self.p(self.net.ROOT,self.net.NM,"Checkpoints")


@contextmanager
def handoff(nm,helper,*,armed=False,owner_local,local_mac,journal,
            now=time.monotonic,sleep=time.sleep):
    """Owned helper protocol (requires separate implementation/approval).
    prepare(baseline_link) -> absolute independent watchdog deadline.
    release_verified(link) -> True only if no shared supplicant objects for
       this PHY and no foreign interface/lease/driver control conflict.
    join_known_group() -> owned private group stream factory/lease.
    stop_owned() -> True only if daemon, group/interface, temporary IP/route
       and control artifacts all gone; watchdog_gone() independently checks.
    No call seeking privilege or network mutation occurs while disarmed.
    """
    must(armed is True and callable(owner_local) and owner_local() is True,"Unarmed")
    baseline=nm.snapshot()
    must(baseline[1][2]==local_mac,"DeclaredMacMismatch")
    cp=None;cp_end=None;helper_started=False;helper_end=None
    failure=None
    try:
        # GUI privilege prompt and helper preparation happen *before* WiFi
        # disruption. Helper is inert while waiting for parent command.
        helper_started=True
        helper_end=helper.prepare(baseline[1])
        must(type(helper_end) in (float,int) and now()+45<helper_end<=now()+80,"WatchdogInvalid")
        journal.write("pending",baseline[2])
        cp_start=now();cp=nm.checkpoint();cp_end=cp_start+150
        must(helper_end+40<cp_end-10 and now()+40<helper_end,"WatchdogInvalid")
        nm.release(baseline)
        ready_end=min(now()+8,helper_end-20)
        while now()<ready_end:
            if nm.released() and helper.release_verified(baseline[1]) is True:break
            sleep(.10)
        else:raise Blocked("SharedOwnershipNotReleased")
        lease=helper.join_known_group()
        must(now()<helper_end and helper.guard() is True,"GroupLeaseInvalid")
        yield lease
    except BaseException as exc:
        failure=exc
        raise
    finally:
        clean=not helper_started
        if helper_started:
            try:clean=helper.stop_owned() is True
            except Exception:clean=False
        # If explicit cleanup did not finish, allow the independently armed
        # watchdog to kill the exact cgroup before any NM reactivation.
        if not clean and helper_end is not None:
            until=min(helper_end+42,cp_end-2 if cp_end is not None else helper_end+42)
            while now()<until:
                try:clean=helper.watchdog_gone() is True
                except Exception:clean=False
                if clean:break
                sleep(.10)
        if cp is not None:
            if clean:
                try:nm.rollback(cp)
                except Exception:pass
            # Service-side timeout remains recovery authority if explicit
            # rollback failed. Never force another network configuration.
            until=max(now()+20,cp_end+20)
            stable_since=None
            while now()<until:
                try:
                    match=clean and nm.restored(baseline) is True
                except Exception:
                    match=False
                if not match:
                    stable_since=None
                elif stable_since is None:
                    stable_since=now()
                elif now()-stable_since>=1:
                    journal.write("restored",baseline[2])
                    break
                sleep(.25)
            else:
                journal.write("unverified",baseline[2])
                if failure is None:raise Blocked("RollbackUnverified")
        elif not clean:
            if failure is None:raise Blocked("HelperCleanupUnverified")
