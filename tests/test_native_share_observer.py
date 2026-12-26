"""Offline tests: verify no writable character or successful read."""
import contextlib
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
        props = observer.discovery.payload(b"12", b"lbg-NS01-G2")
        value = props["ScanResponseServiceData"]["0000ffff" + observer.discovery.BASE]
        self.assertEqual(bytes(value)[10:21], b"lbg-NS01-G2")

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
