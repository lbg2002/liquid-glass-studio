#!/usr/bin/python3
"""NS-01 development only: short-lived BlueZ advertisement, no GATT or receiver."""
import argparse
import os
import signal

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

ADV = "org.bluez.LEAdvertisement1"
MANAGER = "org.bluez.LEAdvertisingManager1"
PROPS = "org.freedesktop.DBus.Properties"
PATH = "/org/liquidsend/NativeDiscoveryProbe"
BASE = "-0000-1000-8000-00805f9b34fb"


def payload(token, name=b"lbg-NS01"):
    if len(token) != 2:
        raise ValueError("two-byte test identifier required")
    if not 1 <= len(name) <= 16:
        raise ValueError("name must fit protocol scan response")
    return {
        "Type": dbus.String("peripheral"),
        "Timeout": dbus.UInt16(90),
        "Discoverable": dbus.Boolean(True),
        "ServiceUUIDs": dbus.Array(["00003331-0000-1000-8000-008123456789"], signature="s"),
        "ServiceData": dbus.Dictionary({"000000c8" + BASE: dbus.ByteArray(token + bytes(4))}, signature="sv"),
        "ScanResponseServiceData": dbus.Dictionary({"0000ffff" + BASE: dbus.ByteArray(bytes(8) + token + name + bytes(17-len(name)))}, signature="sv"),
    }


class Advertisement(dbus.service.Object):
    def __init__(self, bus, props, loop):
        super().__init__(bus, PATH)
        self.props = props
        self.loop = loop

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        return self.props if iface == ADV else {}

    @dbus.service.method(ADV, in_signature="", out_signature="")
    def Release(self):
        self.loop.quit()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--advertise", action="store_true", help="broadcast for up to 90 seconds")
    args = p.parse_args()
    props = payload(os.urandom(2))
    if not args.advertise:
        print("Dry run: no radio activity. Use --advertise only for a coordinated discovery test.")
        return 0
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    ident = "/org/bluez/hci0"
    adapter = bus.get_object("org.bluez", ident)
    if not dbus.Interface(adapter, PROPS).Get("org.bluez.Adapter1", "Powered"):
        print("BLOCKED: Bluetooth is off; no change made.")
        return 2
    loop = GLib.MainLoop()
    obj = Advertisement(bus, props, loop)
    mgr = dbus.Interface(adapter, MANAGER)
    registered = False
    def stop(*_):
        loop.quit()
        return False
    def on_ready():
        nonlocal registered
        registered = True
        print("Advertisement registered: lbg-NS01; discovery only, do not select/send.", flush=True)
    def on_error(error):
        print("BLOCKED:", error.get_dbus_name(), flush=True)
        stop()
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, stop)
        GLib.timeout_add_seconds(90, stop)
        mgr.RegisterAdvertisement(PATH, {}, reply_handler=on_ready, error_handler=on_error, timeout=10)
        loop.run()
    finally:
        if registered:
            try:
                mgr.UnregisterAdvertisement(PATH, timeout=5)
            except dbus.DBusException:
                pass
        obj.remove_from_connection()
    return 0 if registered else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except dbus.DBusException as error:
        print("BLOCKED:", error.get_dbus_name())
        raise SystemExit(2)
