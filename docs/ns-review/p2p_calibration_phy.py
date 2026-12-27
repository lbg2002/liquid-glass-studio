"""Isolated spare-radio handoff transaction plan.

Not a general network manager. A future separately installed root supervisor
must pin namespaces by actual nsfs handles, verify current owner/physical
identity and invoke only the fixed command vectors. This module cannot move
an active production PHY and does not launch shell commands itself.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import re
import time
from isolated_p2p_control import Blocked,must

@dataclass(frozen=True,repr=False)
class Namespace:
    name:str
    device:int
    inode:int
    def validate(self):
        must(type(self.name) is str and bool(re.fullmatch(r"liquidsend-cal-(?:home|test)-[0-9a-f]{32}",self.name)) and
             type(self.device) is int and self.device>=0 and type(self.inode) is int and self.inode>0,"CalibrationNamespace")
        return self
    def path(self):return "/run/netns/"+self.validate().name

@dataclass(frozen=True,repr=False)
class Radio:
    phy:str
    identity:str
    iface:str
    index:int
    def validate(self):
        must(type(self.phy) is str and bool(re.fullmatch(r"phy[0-9]+",self.phy)) and
             type(self.identity) is str and bool(re.fullmatch(r"[0-9a-f]{64}",self.identity)) and
             type(self.iface) is str and bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",self.iface)) and
             self.iface!="lo" and type(self.index) is int and self.index>1,"CalibrationRadio")
        return self

@dataclass(frozen=True,repr=False)
class Plan:
    radio:Radio
    home:Namespace
    test:Namespace
    def validate(self):
        self.radio.validate();self.home.validate();self.test.validate()
        must(self.home.name.startswith("liquidsend-cal-home-") and self.test.name.startswith("liquidsend-cal-test-") and
             self.home.name.split("-")[-1]==self.test.name.split("-")[-1] and
             (self.home.device,self.home.inode)!=(self.test.device,self.test.inode),"CalibrationNamespace")
        return self
    def moving_in(self):
        self.validate()
        return ("/usr/sbin/iw","phy",self.radio.phy,"set","netns","name",self.test.path())
    def moving_out(self):
        self.validate()
        return ("/usr/sbin/ip","netns","exec",self.test.name,"/usr/sbin/iw","phy",self.radio.phy,"set","netns","name",self.home.path())

@contextmanager
def spare_radio(plan,*,armed=False,owner_local,adapter,now=time.monotonic):
    """Commands only through separately authorized root-owned adapter.

    The actual future supervisor must ensure the namespace pin remains the
    same nsfs inode, bind no unrelated processes/mounts, require idle
    unmanaged spare PHY with one DOWN data netdev and no IP/default route,
    confirm host baseline unaffected, and prove independent cleanup before
    move. There is deliberately no active-NM/sole-radio fallback.
    """
    must(armed is True and owner_local() is True,"CalibrationUnarmed")
    plan.validate()
    must(adapter.distinct_unused_spare(plan) is True and adapter.no_existing_network_owner(plan) is True and
         adapter.namespaces_pinned(plan) is True and adapter.isolated_empty(plan.test) is True,
         "CalibrationSpareNotVerified")
    end=adapter.arm_independent_return(plan,plan.moving_out())
    must(type(end) in (float,int) and now()+20<end<=now()+120,"CalibrationWatchdog")
    moved=False
    try:
        # Must journal original PHY+identity+namespace ownership prior to
        # sending any command. Failure after partial move still invokes
        # independent return; do not rely on moved bool to decide cleanup.
        must(adapter.journal_ready(plan) is True,"CalibrationWatchdog")
        must(adapter.namespaces_pinned(plan) is True and adapter.distinct_unused_spare(plan) is True,
             "CalibrationSpareNotVerified")
        moved=True
        must(adapter.move_exact(plan,plan.moving_in()) is True,"CalibrationMoveFailed")
        must(adapter.test_owns_exact_phy(plan) is True and adapter.host_baseline_intact(plan) is True,
             "CalibrationMoveUnverified")
        yield plan
    finally:
        if moved:
            # Independent watchdog uses the pinned namespace handles and
            # physical radio fingerprint; never guesses by interface name.
            # Do not destroy named namespace or allow reuse while unresolved.
            clean=adapter.stop_owned_children(plan) is True
            if clean:
                try:clean=adapter.return_exact(plan,plan.moving_out()) is True
                except Exception:clean=False
            if clean:clean=adapter.home_owns_exact_phy(plan) is True and adapter.host_baseline_intact(plan) is True
            if not clean:
                clean=adapter.wait_independent_return(plan,end) is True
            must(clean and adapter.home_owns_exact_phy(plan) is True and adapter.host_baseline_intact(plan) is True,
                 "CalibrationReturnUnverified")
        must(adapter.close_verified_pins(plan) is True,"CalibrationNamespaceCleanupUnverified")
