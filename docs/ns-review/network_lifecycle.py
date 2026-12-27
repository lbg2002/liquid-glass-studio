"""Synthetic state machine for P2P resource ownership. No D-Bus/network operations."""
from dataclasses import dataclass, field


@dataclass
class Trial:
    baseline: frozenset
    deadline: int
    last: int
    phase: str = "starting-find"
    pending_find: bool = True
    pending_connection: bool = False
    own_find: bool = False
    own_connection: str | None = None
    stopping_find: bool = False
    stopping_connection: bool = False
    actions: list = field(default_factory=list)

    @classmethod
    def start(cls, now, baseline, *, identity_verified, isolated, consent, exclusive_find):
        # StartFind is device-wide: require proof of exclusive find ownership before issuing.
        if not (identity_verified and isolated and consent and exclusive_find):
            return None
        result = cls(frozenset(baseline), now + 20, now)
        result.actions.append(("start-find", None))
        return result

    def cleanup(self):
        if self.phase != "releasing":
            self.phase = "releasing"
            self.deadline = self.last + 15
        # Wait for activation reply before closing find; no unknown path may be deleted.
        if self.pending_connection or self.pending_find:
            return
        if self.own_connection is not None and not self.stopping_connection:
            self.actions.append(("deactivate-owned", self.own_connection))
            self.stopping_connection = True
        elif self.own_connection is None and self.own_find and not self.stopping_find:
            self.actions.append(("stop-owned-find", None))
            self.stopping_find = True

    def event(self, now, event, obj=None):
        if self.phase in {"done", "recovery-blocked"}:
            return
        if event == "owner-lost":
            # Paths from former D-Bus owner must never be reused.
            self.phase = "recovery-blocked"
            return
        if now < self.last:
            self.cleanup()
            return
        self.last = now
        if self.phase == "releasing" and now >= self.deadline:
            self.phase = "recovery-blocked"
            return
        if now >= self.deadline:
            self.cleanup()

        if event == "find-confirmed" and self.pending_find:
            self.pending_find = False
            self.own_find = True
            if self.phase == "releasing":
                self.cleanup()
            else:
                self.phase = "finding"
            return
        if event == "find-failed" and self.pending_find:
            self.pending_find = False
            self.cleanup()
            return
        if event == "connection-created" and self.pending_connection:
            self.pending_connection = False
            # Only a response positively correlated to our own volatile activation;
            # never infer ownership from a peer, a guessed path or the path prefix.
            if not isinstance(obj, str) or not obj or obj in self.baseline:
                self.phase = "recovery-blocked"
                return
            self.own_connection = obj
            if self.phase == "releasing":
                self.cleanup()
            return
        if event == "activation-failed" and self.pending_connection:
            self.pending_connection = False
            self.cleanup()
            return
        if event in {"baseline-changed", "cancel", "fail", "complete"}:
            self.cleanup()
            return
        if self.phase == "finding" and event == "authenticated-peer-found":
            self.phase = "activating"
            self.pending_connection = True
            self.deadline = now + 20
            self.actions.append(("activate-volatile", None))
        elif self.phase == "activating" and event == "route-verified" and self.own_connection:
            self.phase = "active"
            self.deadline = now + 90
        elif self.phase == "releasing" and event == "connection-gone" and self.own_connection == obj:
            self.own_connection = None
            self.cleanup()
        elif self.phase == "releasing" and event == "find-stopped" and self.stopping_find:
            self.own_find = False
        elif self.phase == "releasing" and event == "verify-restored":
            # obj is synthetic boolean tuple: baseline unchanged, our objects absent.
            clean = (obj == (True, True) and not self.pending_connection and
                     not self.pending_find and self.own_connection is None and not self.own_find)
            self.phase = "done" if clean else "recovery-blocked"
