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

    def test_packaged_client_resolves_distinct_go_device_without_checkout(self):
        from pathlib import Path
        import tempfile, shutil, subprocess, sys
        # Mirror exactly the DEB payload. A checkout on sys.path can mask
        # a missing lazy import until after the original Wi-Fi is released.
        with tempfile.TemporaryDirectory() as root:
            for name in n.FILES:
                shutil.copyfile(Path(__file__).with_name(name), Path(root)/name)
            subprocess.run([sys.executable, "-I", "-B", "-c", """
import sys
sys.path.insert(0, sys.argv[1])
import p2p_l2_runtime, p2p_helper_runtime
from isolated_p2p_control import targeted_bss
class Control:
    def request(self, cmd):
        assert cmd == b'BSS 02:00:00:00:00:02'
        return (b'bssid=02:00:00:00:00:02\\nfreq=2412\\nage=0\\n'
                b'flags=[WPA2-PSK-CCMP][P2P]\\n'
                b'ie=00094449524543542d4162dd12506f9a090202000001030600020000000001')
go = targeted_bss(Control(), ssid=b'DIRECT-Ab', bssid='02:00:00:00:00:02',
                  offered_mac='02:00:00:00:00:01', freq=2412, owner_guard=lambda: True)
assert go == '02:00:00:00:00:01'
""",root],check=True,timeout=5)
