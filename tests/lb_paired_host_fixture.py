"""Isolated process fixture, not an installed launcher."""
import os
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"integrations/native-host")]
from liquid_island.browser_pairing import BrowserPairing
from transport import ReadOnlyClient,Gio
from runtime import run_paired_host

def client(grant):
    bus=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
    return ReadOnlyClient(bus,grant)

if __name__=="__main__":
    sys.exit(run_paired_host(sys.argv[1:],"chrome-extension://"+"a"*32+"/","browser.chrome",BrowserPairing(),client))
