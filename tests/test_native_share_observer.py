"""Offline tests: verify no writable character or successful read."""
import base64
import contextlib
import json
import os
import subprocess
import importlib.util
import io
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("observer", Path(__file__).resolve().parents[1] / "scripts/native-share-gatt-observer.py")
observer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(observer)


class TestObserver(unittest.TestCase):
    def test_only_status_read(self):
        objects = observer.structures()
        self.assertEqual(set(objects), {observer.SVC, observer.CHAR})
        self.assertEqual(objects[observer.CHAR][observer.CHARACTERISTIC]["Flags"], ["read"])
        self.assertFalse(hasattr(observer.Status, "WriteValue"))

    def test_full_shape_is_reject_only(self):
        objects = observer.structures(True)
        self.assertEqual(set(objects), {observer.SVC, observer.CHAR, observer.P2P})
        self.assertEqual(objects[observer.P2P][observer.CHARACTERISTIC]["Flags"], ["write", "write-without-response"])
        class Untouchable:
            def __getattribute__(self, name):
                raise AssertionError("payload/options must not be accessed")
        observation = observer.Observation()
        # Call the D-Bus method body unbound with synthetic dummy self.
        dummy = type("Dummy", (), {"observation": observation})()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(observer.Denied):
                observer.P2PReject.WriteValue(dummy, Untouchable(), Untouchable())
        self.assertEqual(out.getvalue(), "p2p_write_seen=true\n")

    def test_fresh_label(self):
        props = observer.discovery.payload(b"12", b"lab-NS01-G2")
        value = props["ScanResponseServiceData"]["0000ffff" + observer.discovery.BASE]
        self.assertEqual(bytes(value)[10:21], b"lab-NS01-G2")

    def test_public_status_is_stable_and_offsets(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        fixture = "02:11:22:33:44:55"  # Synthetic only, never transmitted.
        first = observer.build_public_status(fixture)
        second = observer.build_public_status(fixture)
        state = json.loads(first)
        self.assertEqual(set(state), {"state", "key", "mac"})
        self.assertEqual(state["mac"], fixture)
        self.assertNotEqual(state["key"], json.loads(second)["key"])
        public = serialization.load_der_public_key(base64.b64decode(state["key"]))
        self.assertIsInstance(public.curve, ec.SECP256R1)
        obs = observer.Observation(first)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bytes(obs.read({"offset":0})), first)
            self.assertEqual(bytes(obs.read({"offset":22})), first[22:])
            self.assertEqual(bytes(obs.read({"offset":len(first)})), b"")
            with self.assertRaises(observer.InvalidOffset):
                obs.read({"offset":len(first)+1})
            with self.assertRaises(observer.Denied):
                obs.write()

    def test_reject_placeholder_without_disclosure(self):
        for bad in ("02:00:00:00:00:00", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", ""):
            with self.assertRaises(ValueError):
                observer.build_public_status(bad)

    def test_missing_consent_no_live_action(self):
        result = subprocess.run(["/usr/bin/python3", str(Path(observer.__file__)), "--publish-status"],
                                capture_output=True, env={"PYTHONDONTWRITEBYTECODE":"1"})
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"explicit address disclosure authorization", result.stderr)

    def test_shape_child_with_synthetic_request(self):
        binary = Path(os.environ.get("NS01_SHAPE_BIN",str(Path(__file__).resolve().parents[1]/"docs/ns-review/p2p-rust/target/release/ns01-shape")))
        if not binary.is_file():
            self.skipTest("build Rust classifier first")
        status = observer.build_public_status("02:11:22:33:44:55")
        peer = json.loads(observer.build_public_status("02:11:22:33:44:66"))
        request = json.dumps({"id":"test", "ssid":"AQID","psk":"BAUG","mac":"BwgJ",
                              "port":1234,"key":peer["key"],"unknown-fixture":"DO_NOT_ECHO"}).encode()
        child = observer.ShapeProcess(str(binary),status)
        obs = observer.Observation(status,child)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(observer.Denied):
                obs.write(request)
            with self.assertRaises(observer.Denied):
                obs.write(b"second-request")
            child.finish()
        self.assertIn("shape_result=FormatRejected",out.getvalue())
        self.assertIn("public_key_valid=true",out.getvalue())
        self.assertIn("ciphertext_shape=true",out.getvalue())
        self.assertIn("unknown_fields=true",out.getvalue())
        self.assertNotIn("DO_NOT_ECHO",out.getvalue())
        self.assertNotIn("second-request",out.getvalue())

    def test_shape_child_oversize_denies(self):
        binary = Path(os.environ.get("NS01_SHAPE_BIN",str(Path(__file__).resolve().parents[1]/"docs/ns-review/p2p-rust/target/release/ns01-shape")))
        if not binary.is_file():
            self.skipTest("build Rust classifier first")
        child = observer.ShapeProcess(str(binary), observer.build_public_status("02:11:22:33:44:55"))
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            child.classify_once(b"X"*4097)
            child.finish()
        self.assertEqual(out.getvalue(),"shape_result=NoCompleteFrame\n")

    def test_g5_prefixed_json_and_metadata_are_only_categories(self):
        binary = Path(os.environ.get("NS01_SHAPE_BIN",str(Path(__file__).resolve().parents[1]/"docs/ns-review/p2p-rust/target/release/ns01-shape")))
        if not binary.is_file():
            self.skipTest("build Rust classifier first")
        status = observer.build_public_status("02:11:22:33:44:55")
        peer = json.loads(observer.build_public_status("02:11:22:33:44:66"))
        request = b"\xff\x00" + json.dumps({"ssid":"AQID","psk":"BAUG","mac":"BwgJ",
                              "port":"bad-type","key":peer["key"],"unknown-fixture":"DO_NOT_ECHO"}).encode()
        child = observer.ShapeProcess(str(binary),status,diagnose=True)
        obs = observer.Observation(status,child)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(observer.Denied):
                obs.write(request,{"type":"request","prepare-authorize":True,"offset":123,
                                   "device":"DO_NOT_ECHO","mtu":999})
            child.finish()
        text=out.getvalue()
        for line in ("write_type=request","prepare_authorize=true","write_offset=nonzero",
                     "diagnostic_stage=JsonObjectSchemaMismatch","prefixed_json_candidate=true",
                     "public_key_valid=true","ciphertext_shape=true","unknown_fields=true"):
            self.assertIn(line,text)
        for secret in ("DO_NOT_ECHO","123","999","AQID","bad-type"):
            self.assertNotIn(secret,text)

    def test_offline_schema_v2_paired_legacy_and_revised_batches(self):
        import struct
        binary = Path(os.environ.get("NS01_SHAPE_BIN",str(Path(__file__).resolve().parents[1]/"docs/ns-review/p2p-rust/target/release/ns01-shape")))
        if not binary.is_file():
            self.skipTest("build Rust classifier first")
        local = json.loads(observer.build_public_status("02:11:22:33:44:55"))
        for _ in range(64):
            peer = json.loads(observer.build_public_status("02:11:22:33:44:66"))
            if "/" in peer["key"]:
                break
        self.assertIn("/", peer["key"])
        fixture = {"key":peer["key"], "ssid":"/w==", "psk":"/w==", "mac":"/w==",
                   "port":1, "DO_NOT_ECHO":{"private":"DO_NOT_ECHO"}}
        wire = json.dumps(fixture).replace("/", r"\/").encode()
        local_der=base64.b64decode(local["key"])
        frame=struct.pack(">HH",len(local_der),len(wire))+local_der+wire
        def run(mode):
            r=subprocess.run([str(binary),mode], input=frame, capture_output=True,check=True)
            self.assertEqual(r.stderr,b"")
            self.assertNotIn(b"DO_NOT_ECHO", r.stdout)
            self.assertNotIn(b"/w==", r.stdout)
            return json.loads(r.stdout)
        g5=run("--authorized-framing-window")
        v2=run("--offline-schema-v2")
        self.assertEqual(g5["stage"],"JsonObjectSchemaMismatch")
        self.assertFalse(g5["public_key_valid"])
        self.assertFalse(g5["ciphertext_shape"])
        self.assertEqual(v2["stage"],"JsonObjectSchemaMismatch")
        self.assertTrue(v2["public_key_valid"])
        self.assertTrue(v2["ciphertext_shape"])
        self.assertTrue(v2["unknown_container"])
        self.assertEqual(v2["key_format"],"Spki")
        self.assertTrue(v2["unknown_fields"])

    def test_g5_requires_shape_flag(self):
        result=subprocess.run(["/usr/bin/python3",str(Path(observer.__file__)),"--diagnose-framing"],
                              capture_output=True,env={"PYTHONDONTWRITEBYTECODE":"1"})
        self.assertEqual(result.returncode,2)
        self.assertIn(b"requires authorized shape observation",result.stderr)

    def test_shape_extra_authorization_required(self):
        result = subprocess.run(["/usr/bin/python3", str(Path(observer.__file__)),
                                 "--observe","--full-shape","--publish-status",
                                 "--allow-local-wifi-mac-disclosure","--classify-request-shape"],
                                capture_output=True, env={"PYTHONDONTWRITEBYTECODE":"1"})
        self.assertEqual(result.returncode,2)
        self.assertIn(b"explicit request observation authorization",result.stderr)

    def test_denied_without_payload(self):
        observation = observer.Observation()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for _ in range(3):
                with self.assertRaises(observer.Denied):
                    observation.read()
        self.assertEqual(observation.count, 3)
        self.assertEqual(out.getvalue(), "status_read_seen=true\n")
        self.assertEqual(observer.Denied._dbus_error_name, "org.bluez.Error.NotPermitted")


if __name__ == "__main__":
    unittest.main()
