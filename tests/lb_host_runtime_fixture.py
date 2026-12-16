"""Synthetic paired client fixture; never installed as a browser host."""
import os
import sys
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sdk"), str(ROOT / "integrations/native-host")]
from runtime import run_host
from transport import ReadOnlyClient, Gio


def factory():
    bus = Gio.DBusConnection.new_for_address_sync(
        os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    grant = dict(adapterId="browser.chrome", profileRef="01"*16, generation="02"*16,
                 key="ab"*32, scopes=["downloads.read"], expiresAt=int(time.time())+60)
    return ReadOnlyClient(bus, grant)


if __name__ == "__main__":
    sys.exit(run_host(sys.argv[1:], "chrome-extension://" + "a"*32 + "/", factory))
