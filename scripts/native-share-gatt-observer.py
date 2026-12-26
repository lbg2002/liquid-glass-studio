#!/usr/bin/python3
"""NS-01 discovery/STATUS read observation only; deliberately deny all requests."""
import argparse
import importlib.util
import os
from pathlib import Path
import signal

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

spec = importlib.util.spec_from_file_location("discovery", Path(__file__).with_name("native-share-discovery-probe.py"))
discovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(discovery)
ROOT = "/org/liquidsend/NativeObserver"
SVC = ROOT + "/service0"
CHAR = SVC + "/char0"
P2P = SVC + "/char1"
SERVICE = "org.bluez.GattService1"
CHARACTERISTIC = "org.bluez.GattCharacteristic1"
OBJECTS = "org.freedesktop.DBus.ObjectManager"
PROPS = discovery.PROPS
GATT = "org.bluez.GattManager1"


class Denied(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.NotPermitted"


def structures(full_shape=False):
    result = {
        SVC: {SERVICE: {"UUID": "00009955" + discovery.BASE, "Primary": dbus.Boolean(True)}},
        CHAR: {CHARACTERISTIC: {"UUID": "00009954" + discovery.BASE,
                               "Service": dbus.ObjectPath(SVC),
                               "Flags": dbus.Array(["read"], signature="s")}},
    }
    if full_shape:
        result[P2P] = {CHARACTERISTIC: {
            "UUID": "00009953" + discovery.BASE,
            "Service": dbus.ObjectPath(SVC),
            "Flags": dbus.Array(["write", "write-without-response"], signature="s"),
        }}
    return result


class Observation:
    def __init__(self):
        self.count = 0
        self.write_count = 0

    def read(self):
        self.count += 1
        print("status_read_seen=true", flush=True) if self.count == 1 else None
        raise Denied("Discovery observation only")

    def write(self):
        self.write_count += 1
        if self.write_count == 1:
            print("p2p_write_seen=true", flush=True)
        raise Denied("Discovery observation only")


class App(dbus.service.Object):
    def __init__(self, bus, full_shape):
        super().__init__(bus, ROOT)
        self.full_shape = full_shape

    @dbus.service.method(OBJECTS, in_signature="", out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return structures(self.full_shape)


class Node(dbus.service.Object):
    def __init__(self, bus, path, full_shape=False):
        super().__init__(bus, path)
        self.path = path
        self.full_shape = full_shape

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        return structures(self.full_shape)[self.path].get(iface, {})


class Status(Node):
    def __init__(self, bus, observation, full_shape=False):
        super().__init__(bus, CHAR, full_shape)
        self.observation = observation

    @dbus.service.method(CHARACTERISTIC, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, _options):
        # No inspection, logging, or retention of device/address/options.
        return self.observation.read()


class P2PReject(Node):
    def __init__(self, bus, observation):
        super().__init__(bus, P2P, True)
        self.observation = observation

    @dbus.service.method(CHARACTERISTIC, in_signature="aya{sv}", out_signature="")
    def WriteValue(self, _value, _options):
        # D-Bus delivers arguments, but never inspect, parse, copy, log or retain them.
        self.observation.write()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observe", action="store_true")
    parser.add_argument("--full-shape", action="store_true", help="include reject-only public P2P characteristic")
    args = parser.parse_args()
    if not args.observe:
        print("Dry run: no radio access")
        return 0
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    adapter = bus.get_object("org.bluez", "/org/bluez/hci0")
    if not dbus.Interface(adapter, PROPS).Get("org.bluez.Adapter1", "Powered"):
        print("BLOCKED: Bluetooth off; no change made.")
        return 2
    loop = GLib.MainLoop()
    observation = Observation()
    name = b"lbg-NS01-G2" if args.full_shape else b"lbg-NS01"
    nodes = [App(bus, args.full_shape), Node(bus, SVC, args.full_shape),
             Status(bus, observation, args.full_shape)]
    if args.full_shape:
        nodes.append(P2PReject(bus, observation))
    nodes.append(discovery.Advertisement(bus, discovery.payload(os.urandom(2), name), loop))
    gatt = dbus.Interface(adapter, GATT)
    adv = dbus.Interface(adapter, discovery.MANAGER)
    ready = {"gatt": False, "adv": False}
    cleanup_ok = True

    def stop(*_):
        loop.quit()
        return False

    def on_error(error):
        print("BLOCKED:", error.get_dbus_name(), flush=True)
        stop()

    def on_adv():
        ready["adv"] = True
        print("Observer ready:", name.decode("ascii"), "; selection is expected to fail; no receive.", flush=True)

    def on_gatt():
        ready["gatt"] = True
        adv.RegisterAdvertisement(discovery.PATH, {}, reply_handler=on_adv, error_handler=on_error, timeout=10)

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, stop)
        GLib.timeout_add_seconds(90, stop)
        gatt.RegisterApplication(ROOT, {}, reply_handler=on_gatt, error_handler=on_error, timeout=10)
        loop.run()
    finally:
        for registered, action, path in ((ready["adv"], adv.UnregisterAdvertisement, discovery.PATH),
                                         (ready["gatt"], gatt.UnregisterApplication, ROOT)):
            if registered:
                try:
                    action(path, timeout=5)
                except dbus.DBusException as error:
                    if error.get_dbus_name() != "org.bluez.Error.DoesNotExist":
                        cleanup_ok = False
        for node in reversed(nodes):
            node.remove_from_connection()
        print("status_read_seen=" + str(observation.count > 0).lower(), flush=True)
        print("p2p_write_seen=" + str(observation.write_count > 0).lower(), flush=True)
        print("explicit_cleanup=" + str(cleanup_ok).lower(), flush=True)
    return 0 if all(ready.values()) and cleanup_ok else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except dbus.DBusException as error:
        print("BLOCKED:", error.get_dbus_name())
        raise SystemExit(2)
