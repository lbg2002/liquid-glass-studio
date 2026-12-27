"""Synthetic trust manifest policy; no system install or access."""
import hashlib
import unittest
from unittest.mock import patch
import privileged_install_guard as n
class TestGuard(unittest.TestCase):
    def test_fixed_root_manifest_and_hash(self):
        blob=b"fixture"
        manifest="\n".join(hashlib.sha256(blob).hexdigest()+"  "+x for x in sorted(n.FILES)).encode()
        def read(path,limit):return manifest if path.name=="SHA256SUMS" else blob
        with patch.object(n.os,"geteuid",return_value=0),patch.object(n,"_read_trusted",side_effect=read):
            self.assertTrue(n.verify_install())
        def altered(path,limit):return manifest if path.name=="SHA256SUMS" else b"changed"
        with patch.object(n.os,"geteuid",return_value=0),patch.object(n,"_read_trusted",side_effect=altered),self.assertRaises(n.Refused):
            n.verify_install()
    def test_reject_foreign_and_traversal_manifest(self):
        for bad in (b"0"*64+b"  ../helper.py",b"0"*64+b"  external.py",b""):
            with self.assertRaises(n.Refused):n._manifest(bad)
    def test_root_required(self):
        with patch.object(n.os,"geteuid",return_value=1000),patch.object(n,"_read_trusted",side_effect=AssertionError),self.assertRaises(n.Refused):
            n.verify_install()
