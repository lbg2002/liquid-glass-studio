import unittest
from network_lifecycle import Trial


def trial(**kwargs):
    options = dict(identity_verified=True, isolated=True, consent=True, exclusive_find=True)
    options.update(kwargs)
    return Trial.start(0, {"wifi", "vpn"}, **options)


class TestTrial(unittest.TestCase):
    def active(self):
        t = trial()
        t.event(1, "find-confirmed")
        t.event(2, "authenticated-peer-found")
        t.event(3, "connection-created", "ours")
        t.event(4, "route-verified")
        self.assertEqual(t.phase, "active")
        return t

    def test_missing_prerequisite(self):
        for key in ("identity_verified", "isolated", "consent", "exclusive_find"):
            self.assertIsNone(trial(**{key:False}))

    def test_clean_completion_and_duplicates(self):
        t = self.active()
        t.event(5, "complete")
        t.event(6, "cancel")
        t.event(7, "connection-gone", "ours")
        t.event(8, "find-stopped")
        t.event(9, "verify-restored", (True, True))
        self.assertEqual(t.phase,"done")
        self.assertEqual(t.actions,[("start-find",None),("activate-volatile",None),
                                    ("deactivate-owned","ours"),("stop-owned-find",None)])

    def test_cancel_during_find_waits_for_confirmation(self):
        t = trial()
        t.event(1,"cancel")
        self.assertEqual(t.actions,[("start-find",None)])
        t.event(2,"find-confirmed")
        self.assertEqual(t.actions[-1],("stop-owned-find",None))

    def test_cancel_during_activation_releases_late_owned(self):
        t = trial()
        t.event(1,"find-confirmed")
        t.event(2,"authenticated-peer-found")
        t.event(3,"cancel")
        self.assertEqual(t.actions[-1],("activate-volatile",None))
        t.event(4,"connection-created","ours")
        self.assertEqual(t.actions[-1],("deactivate-owned","ours"))

    def test_preexisting_never_deactivated(self):
        t = trial()
        t.event(1,"find-confirmed")
        t.event(2,"authenticated-peer-found")
        t.event(3,"connection-created","vpn")
        self.assertEqual(t.phase,"recovery-blocked")
        self.assertNotIn(("deactivate-owned","vpn"),t.actions)

    def test_failed_find_no_global_stop(self):
        t=trial()
        t.event(1,"find-failed")
        self.assertEqual(t.actions,[("start-find",None)])

    def test_unrelated_disappearance_ignored(self):
        t = self.active()
        t.event(5,"baseline-changed")
        t.event(6,"connection-gone","vpn")
        self.assertEqual(t.own_connection,"ours")
        self.assertNotIn(("stop-owned-find",None), t.actions)

    def test_recovery_requires_stable_baseline(self):
        t = self.active()
        t.event(5,"baseline-changed")
        t.event(6,"connection-gone","ours")
        t.event(7,"find-stopped")
        t.event(8,"verify-restored",(False,True))
        self.assertEqual(t.phase,"recovery-blocked")

    def test_owner_lost_does_not_use_stale_path(self):
        t = self.active()
        t.event(5,"owner-lost")
        t.event(6,"cancel")
        self.assertEqual(t.phase,"recovery-blocked")
        self.assertNotIn(("deactivate-owned","ours"),t.actions)

    def test_timeout_unresolved_ownership(self):
        t=trial()
        t.event(20,"tick")
        t.event(35,"tick")
        self.assertEqual(t.phase,"recovery-blocked")
        self.assertEqual(t.actions,[("start-find",None)])


if __name__ == "__main__":
    unittest.main()
