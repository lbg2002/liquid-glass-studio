#!/usr/bin/python3
"""NS-01 discovery/STATUS read observation only; deliberately deny all requests."""
import argparse
import base64
import json
import re
import resource
import struct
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


class ShapeProcess:
    """One pre-started child, one bounded frame; never logs or retains P2P values."""
    allowed_reasons = {"Unarmed", "Consumed", "FormatRejected", "NoEncryptedShape",
                       "PublicKeyRejected", "ShapeOnlyRejected"}
    flags = {"public_key_present", "public_key_valid", "ciphertext_shape", "unknown_fields"}

    diagnostic_stages = {"TooLargeOrEmpty", "InvalidLocalPublicKey", "NotUtf8", "JsonIncomplete",
                         "JsonMalformed", "JsonNonObject", "JsonObjectSchemaMismatch",
                         "JsonObjectReferenceShape", "FrameRejected"}
    diagnostic_flags = {"key_member_present", "public_key_valid", "ciphertext_shape",
                        "unknown_fields", "prefixed_json_candidate"}

    def __init__(self, binary, status, diagnose=False):
        public = base64.b64decode(json.loads(status)["key"], validate=True)
        if not 1 <= len(public) <= 128:
            raise ValueError("invalid public status")
        self.public = public
        self.diagnose = diagnose
        self.used = False
        self.forwarded = False
        self.child = subprocess.Popen([binary, "--authorized-framing-window" if diagnose else "--authorized-shape-window"], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={},
                                      close_fds=True, bufsize=0)
        os.set_blocking(self.child.stdin.fileno(), False)

    def classify_once(self, value, options=None):
        if self.used:
            return
        self.used = True
        if self.diagnose:
            # Only fixed categories from documented BlueZ WriteValue options.
            # Never inspect device path, address, MTU, exact offset or length.
            options = options or {}
            kind = options.get("type")
            print("write_type=" + (str(kind) if kind in ("request","command","reliable") else "unknown"), flush=True)
            print("prepare_authorize=" + ("true" if options.get("prepare-authorize") == True else "false"), flush=True)
            offset = options.get("offset")
            category = "absent" if offset is None else "zero" if offset == 0 else "nonzero"
            print("write_offset=" + category, flush=True)
        try:
            if not isinstance(value, bytes) or not 1 <= len(value) <= 4096:
                return
            header = struct.pack(">HH", len(self.public), len(value))
            n = os.writev(self.child.stdin.fileno(), (header, self.public, value))
            self.forwarded = n == len(header) + len(self.public) + len(value)
        except (OSError, ValueError):
            self.forwarded = False
        finally:
            self.child.stdin.close()
            self.child.stdin = None

    def finish(self):
        if self.child.stdin is not None:
            self.child.stdin.close()
            self.child.stdin = None
        try:
            self.child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()
            self.child.stdout.close()
            print("shape_result=ChildTimeout", flush=True)
            return
        output = self.child.stdout.read(512)
        self.child.stdout.close()
        if not self.forwarded or self.child.returncode:
            print("shape_result=NoCompleteFrame", flush=True)
            return
        try:
            data = json.loads(output)
            field = "stage" if self.diagnose else "result"
            flags = self.diagnostic_flags if self.diagnose else self.flags
            allowed = self.diagnostic_stages if self.diagnose else self.allowed_reasons
            if not isinstance(data, dict) or set(data) != flags | {field}:
                raise ValueError()
            if data[field] not in allowed or any(type(data[x]) is not bool for x in flags):
                raise ValueError()
        except (ValueError, TypeError):
            print("shape_result=ChildOutputRejected", flush=True)
            return
        print(("diagnostic_stage=" if self.diagnose else "shape_result=") + data[field], flush=True)
        for flag in sorted(flags):
            print(flag + "=" + str(data[flag]).lower(), flush=True)


class Observation:
    def __init__(self, public_status=None, shape_process=None):
        self.public_status = public_status
        self.shape_process = shape_process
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

    def write(self, value=None, options=None):
        self.write_count += 1
        if self.write_count == 1:
            print("p2p_write_seen=true", flush=True)
        try:
            if self.shape_process is not None:
                self.shape_process.classify_once(value, options)
        finally:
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

    @dbus.service.method(CHARACTERISTIC, in_signature="aya{sv}", out_signature="", byte_arrays=True)
    def WriteValue(self, _value, _options):
        # Default never examines value. Explicit G4 mode forwards one bounded frame.
        # Never inspect options or touch network. Unconditionally raises Denied.
        self.observation.write(_value, _options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observe", action="store_true")
    parser.add_argument("--full-shape", action="store_true", help="include reject-only public P2P characteristic")
    parser.add_argument("--publish-status", action="store_true", help="return public STATUS only, still reject all P2P")
    parser.add_argument("--allow-local-wifi-mac-disclosure", action="store_true", help="explicitly authorize local Wi-Fi MAC disclosure to nearby clients")
    parser.add_argument("--classify-request-shape", action="store_true")
    parser.add_argument("--diagnose-framing", action="store_true")
    parser.add_argument("--allow-request-shape-observation", action="store_true")
    parser.add_argument("--classifier-binary", default=str(Path(__file__).resolve().parents[1]/"docs/ns-review/p2p-rust/target/release/ns01-shape"))
    args = parser.parse_args()
    if args.diagnose_framing and not args.classify_request_shape:
        parser.error("framing diagnosis requires authorized shape observation")
    if args.classify_request_shape and not (args.publish_status and args.allow_request_shape_observation):
        parser.error("shape observation requires STATUS mode and explicit request observation authorization")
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
    child = None
    if args.classify_request_shape:
        try:
            # Inherit disabled core dumps into child. Never fork after inbound request.
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            if not Path(args.classifier_binary).is_absolute():
                raise ValueError()
            child = ShapeProcess(args.classifier_binary, status, args.diagnose_framing)
        except (OSError, ValueError):
            print("BLOCKED: bounded classifier unavailable.")
            return 2
    observation = Observation(status, child)
    name = (b"lab-NS01-G5" if args.diagnose_framing else
            b"lab-NS01-G4" if args.classify_request_shape else
            b"lab-NS01-G3" if args.publish_status else
            b"lab-NS01-G2" if args.full_shape else b"lab-NS01")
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
        if child is not None:
            child.finish()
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
