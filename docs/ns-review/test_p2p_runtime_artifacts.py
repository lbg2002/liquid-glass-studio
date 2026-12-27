"""Only synthetic root-dir layout; no real /run cleanup."""
from pathlib import Path
import os
import tempfile
import unittest
from p2p_runtime_artifacts import remove_verified
class Test(unittest.TestCase):
    def test_only_verified_known_plans_deleted(self):
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);d=r/"liquidsend-p2p-0123456789abcdef0123456789abcdef";d.mkdir(mode=0o700)
            f=d/"owned-base-plan.json";f.write_text("fixture");f.chmod(0o600)
            self.assertFalse(remove_verified(d,armed=False,_uid=os.getuid(),_run_root=r))
            self.assertTrue(f.is_file())
            self.assertTrue(remove_verified(d,armed=True,_uid=os.getuid(),_run_root=r))
            self.assertFalse(d.exists())
    def test_unexpected_file_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);d=r/"liquidsend-p2p-0123456789abcdef0123456789abcdef";d.mkdir(mode=0o700)
            f=d/"unknown";f.write_text("fixture")
            self.assertFalse(remove_verified(d,armed=True,_uid=os.getuid(),_run_root=r))
            self.assertTrue(f.exists())
