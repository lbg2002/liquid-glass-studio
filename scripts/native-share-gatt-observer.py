#!/usr/bin/python3
"""NS-01 discovery/STATUS read observation only; deliberately deny all requests."""
import argparse
import base64
import json
import re
import subprocess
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


class InvalidOffset(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.InvalidOffset"


def build_public_status(address):
    # Called only after explicit consent and local interface verification.
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", address):
        raise ValueError("invalid local address")
    raw = bytes.fromhex(address.replace(":", ""))
    if not any(raw) or raw[0] & 1 or raw == b"\x02\x00\x00\x00\x00\x00":
        raise ValueError("invalid local address")
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    del key  # no private serialization, persistent storage, or agreement
    return json.dumps({"state": 0, "key": base64.b64encode(public).decode("ascii"),
                       "mac": address.upper()}, separators=(",", ":")).encode("utf-8")


def authorized_wifi_status():
    # Only called by --publish-status with separate explicit disclosure flag.
    # Read just current device status; no connection names or credentials.
    result = subprocess.run(["nmcli", "-t", "-e", "no", "-f", "DEVICE,TYPE,STATE", "device", "status"],
                            env={**os.environ, "LC_ALL": "C"}, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, check=True, timeout=5)
    interfaces = []
    for line in result.stdout.splitlines():
        fields = line.split(":")
        if len(fields) == 3 and fields[1:] == ["wifi", "connected"]:
            interfaces.append(fields[0])
    if len(interfaces) != 1 or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", interfaces[0]):
        raise ValueError("no unique connected Wi-Fi interface")
    path = Path("/sys/class/net") / interfaces[0]
    if not (path.joinpath("wireless").is_dir() or path.joinpath("phy80211").exists()):
        raise ValueError("not verified as wireless")
    return build_public_status(path.joinpath("address").read_text().strip())


class Observation:
    def __init__(self, public_status=None):
        self.public_status = public_status
        self.count = 0
        self.write_count = 0

    def read(self, options=None):
        self.count += 1
        print("status_read_seen=true", flush=True) if self.count == 1 else None
        if self.public_status is None:
            raise Denied("Discovery observation only")
        # BlueZ ATT server handles MTU framing; return the remaining stable value.
        # Only access offset, never inspect/log device or any other option.
        offset = int((options or {}).get("offset", 0))
        if not 0 <= offset <= len(self.public_status):
            raise InvalidOffset("STATUS offset out of range")
        return dbus.ByteArray(self.public_status[offset:])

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
        # Only STATUS offset is used in explicitly authorized mode.
        return self.observation.read(_options)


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
    parser.add_argument("--publish-status", action="store_true", help="return public STATUS only, still reject all P2P")
    parser.add_argument("--allow-local-wifi-mac-disclosure", action="store_true", help="explicitly authorize local Wi-Fi MAC disclosure to nearby clients")
    args = parser.parse_args()
    if args.publish_status and not (args.observe and args.full_shape and args.allow_local_wifi_mac_disclosure):
        parser.error("STATUS publication needs --observe --full-shape and explicit address disclosure authorization")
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
    try:
        status = authorized_wifi_status() if args.publish_status else None
    except (ValueError, OSError, ImportError, subprocess.SubprocessError):
        print("BLOCKED: local Wi-Fi or public status unavailable; no address disclosed.")
        return 2
    observation = Observation(status)
    name = b"lbg-NS01-G3" if args.publish_status else (b"lbg-NS01-G2" if args.full_shape else b"lbg-NS01")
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
        observation.public_status = None
        status = None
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
