"""No certificate creation, device or network access. Synthetic gate tests."""
import json
import unittest
from unittest.mock import patch
import p2p_hardware_certification as n
class Tests(unittest.TestCase):
    def test_missing_independent_evidence_refuses(self):
        with patch.object(n.os,"geteuid",return_value=0),patch.object(n,"certification_present",return_value=False),patch.object(n,"_read_trusted",side_effect=AssertionError):
            self.assertFalse(n.verify_certificate("fixture"))
    def test_all_evidence_matching_hardware_required(self):
        obj={x:True for x in n.KEYS};obj.update(version=2,policy=n.POLICY,identity="fixture")
        for key in n.KEYS-{"version","policy","identity"}:
            bad=obj|{key:False}
            with patch.object(n.os,"geteuid",return_value=0),patch.object(n,"certification_present",return_value=True),patch.object(n,"_read_trusted",return_value=json.dumps(bad).encode()),patch.object(n,"runtime_identity",return_value="fixture"):
                self.assertFalse(n.verify_certificate("fixture"))
        with patch.object(n.os,"geteuid",return_value=0),patch.object(n,"certification_present",return_value=True),patch.object(n,"_read_trusted",return_value=json.dumps(obj).encode()),patch.object(n,"runtime_identity",return_value="other"):
            self.assertFalse(n.verify_certificate("fixture"))

        with patch.object(n.os,"geteuid",return_value=0),patch.object(n,"certification_present",return_value=True),patch.object(n,"_read_trusted",return_value=json.dumps(obj).encode()),patch.object(n,"runtime_identity",return_value="fixture"):
            self.assertTrue(n.verify_certificate("fixture"))

    def test_admission_includes_every_software_and_firmware_digest(self):
        from types import SimpleNamespace
        info="driver: fixture\nversion: 1\nfirmware-version: fw1\nbus-info: fixture\n"
        with patch.object(n,"hardware_identity",return_value="a"*64),patch.object(n,"_digest_trusted",side_effect=lambda p:"old:"+p),patch.object(n.subprocess,"run",return_value=SimpleNamespace(stdout=info)):
            baseline=n.runtime_identity("fixture")
        with patch.object(n,"hardware_identity",return_value="a"*64),patch.object(n,"_digest_trusted",side_effect=lambda p:"new:"+p if p.endswith("SHA256SUMS") else "old:"+p),patch.object(n.subprocess,"run",return_value=SimpleNamespace(stdout=info)):
            self.assertNotEqual(baseline,n.runtime_identity("fixture"))
        with patch.object(n,"hardware_identity",return_value="a"*64),patch.object(n,"_digest_trusted",side_effect=lambda p:"old:"+p),patch.object(n.subprocess,"run",return_value=SimpleNamespace(stdout=info.replace("fw1","fw2"))):
            self.assertNotEqual(baseline,n.runtime_identity("fixture"))
