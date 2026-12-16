import os
import select
import subprocess
import sys
import time
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sdk"), str(ROOT / "integrations/native-host")]
from transport import HEADER, encode, decode

ORIGIN = "chrome-extension://" + "a"*32 + "/"


def frame(value):
    raw = encode(value)
    return HEADER.pack(len(raw)) + raw


def receive(proc, seconds=10):
    end = time.monotonic() + seconds
    def exact(n):
        data = bytearray()
        while len(data) < n:
            remaining = end - time.monotonic()
            if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                raise AssertionError("host response timeout")
            chunk = os.read(proc.stdout.fileno(), n-len(data))
            if not chunk:
                raise AssertionError("host exited before response")
            data.extend(chunk)
        return bytes(data)
    length = HEADER.unpack(exact(HEADER.size))[0]
    if not 0 < length <= 16384:
        raise AssertionError("invalid length")
    return decode(exact(length))


def send(proc, value):
    proc.stdin.write(frame(value))
    proc.stdin.flush()


def update(seq, state):
    return dict(v=1, op="snapshot", data=dict(activityId="d.42.1797379200000",
        seq=seq, state=state, error=None, progress=dict(unit="bytes", done=5,
        total=10, ratePerSec=None, rateSource=None, etaMs=None, etaSource=None)))


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.server = subprocess.Popen(["gjs", "-m", str(ROOT/"tests/lb_bus_fixture.js")])
        self.addCleanup(self.stop_server)
        # Readiness check uses the fixture bus rather than a fixed startup sleep.
        from transport import Gio, GLib, BUS
        bus = Gio.DBusConnection.new_for_address_sync(
            os.environ["DBUS_SESSION_BUS_ADDRESS"],
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
            Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        try:
            for _ in range(100):
                try:
                    bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                        "org.freedesktop.DBus", "GetNameOwner", GLib.Variant("(s)",(BUS,)),
                        None, Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
                    break
                except GLib.Error:
                    time.sleep(.05)
            else:
                self.fail("fixture unavailable")
        finally:
            bus.close_sync(None)

    def stop_server(self):
        if self.server.poll() is None:
            self.server.terminate()
            self.server.wait(timeout=5)

    def start(self, origin=ORIGIN):
        p = subprocess.Popen([sys.executable, str(ROOT/"tests/lb_host_runtime_fixture.py"), origin],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        def cleanup():
            if p.poll() is None:
                p.kill()
                p.wait(timeout=5)
            p.stdin.close()
            p.stdout.close()
        self.addCleanup(cleanup)
        return p

    def connect(self, p):
        send(p, dict(v=1, op="connect"))
        self.assertEqual(receive(p)["op"], "connected")

    def test_last_download_exits(self):
        p = self.start()
        self.connect(p)
        send(p, update(1, "running"))
        self.assertEqual(receive(p)["seq"], 1)
        self.assertIsNone(p.poll())
        send(p, update(2, "completed"))
        self.assertEqual(receive(p)["seq"], 2)
        self.assertEqual(p.wait(timeout=6), 0)

    def test_two_short_tasks_in_one_port(self):
        p = self.start()
        self.connect(p)
        send(p, update(1, "completed"))
        self.assertEqual(receive(p)["seq"], 1)
        other = update(1, "completed")
        other["data"]["activityId"] = "d.43.1797379200000"
        send(p, other)
        self.assertEqual(receive(p)["seq"], 1)
        self.assertEqual(p.wait(timeout=6), 0)

    def test_eof_and_origin(self):
        p = self.start("https://example.invalid/")
        self.assertEqual(p.wait(timeout=3), 1)
        self.assertEqual(p.stdout.read(), b"")
        p = self.start()
        self.connect(p)
        p.stdin.close()
        self.assertEqual(p.wait(timeout=6), 0)

    def test_owner_loss(self):
        p = self.start()
        self.connect(p)
        self.stop_server()
        self.assertEqual(receive(p)["code"], "OWNER_GONE")
        self.assertEqual(p.wait(timeout=6), 1)

    def test_incomplete_frame_timeout(self):
        p = self.start()
        p.stdin.write(HEADER.pack(20)+b"{")
        p.stdin.flush()
        self.assertEqual(receive(p, 5)["code"], "TIMEOUT")
        self.assertEqual(p.wait(timeout=3), 1)


if __name__ == "__main__":
    unittest.main()
