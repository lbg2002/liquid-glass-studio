"""Capability-separated calibration evidence collector contract.

Only independent observers feed this accumulator in an actual future
root-owned calibration service. This pure module cannot write a certificate,
start a radio, read a secret, or grant host permission. Synthetic successes
are deliberately marked synthetic and cannot issue the admission receipt.
"""
from dataclasses import dataclass,field
import re
import time

CASES=frozenset({"normal","cancel","parent_sigkill","helper_sigkill","timeout","association_refused"})
RECEIPT_KEYS=frozenset({"version","identity","scope","cases","same_base_client","all_restored","observer_loss"})
@dataclass
class Evidence:
    identity:str
    # False by definition unless the independently installed measurement
    # collector, distinct from the experiment, proves real provenance.
    synthetic:bool=True
    cases:dict=field(default_factory=dict)
    lost:bool=False
    def observe(self,name,*,same_base_client,continuous_observer,exact_cleanup,baseline_restored,within_budget):
        if name not in CASES or name in self.cases:
            self.lost=True;return False
        if type(continuous_observer) is not bool or not continuous_observer:self.lost=True
        if any(type(x) is not bool for x in (same_base_client,exact_cleanup,baseline_restored,within_budget)):
            self.lost=True;return False
        self.cases[name]=(same_base_client,exact_cleanup and baseline_restored and within_budget)
        return True
    def isolated_l2_summary(self):
        # L2 success scope only; never certifies IPv6 RA prevention on a
        # production network, DHCP, host isolation, Honor, or transfer.
        ok=(bool(re.fullmatch(r"[0-9a-f]{64}",self.identity)) and not self.lost and
            set(self.cases)==CASES and self.cases["normal"]==(True,True) and
            all(clean for _,clean in self.cases.values()))
        return {"version":1,"identity":self.identity,"scope":"synthetic" if self.synthetic else "isolated-l2-observation-only",
                "cases":sorted(self.cases),"same_base_client":bool(ok),"all_restored":bool(ok),"observer_loss":self.lost}
    def admission_certificate(self):
        # There is intentionally *no* route from isolated GO evidence to a
        # production-host certificate: active protection, peripheral fault
        # recovery, independent real provenance/installation remain needed.
        raise RuntimeError("HostIsolationCertificationUnavailable")
