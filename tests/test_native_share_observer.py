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
