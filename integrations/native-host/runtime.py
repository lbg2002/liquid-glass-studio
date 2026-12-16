"""Opt-in Native Messaging process loop for an already verified local pairing.

The caller, not stdin, supplies the trusted origin and authenticated client.
No installation, pairing, browser discovery, control RPC, or network access.
"""
import os
import select
import time

from gi.repository import GLib
from transport import (BUS, IFACE, PATH, HEADER, MAX_FRAME, TERMINAL,
                       TransportError, decode, encode, origin_allowed,
                       integer, snapshot_fields)

SAFE_ERRORS = frozenset(("INVALID", "TOO_LARGE", "TRUNCATED", "FORBIDDEN",
    "REVOKED", "OWNER_GONE", "DISABLED", "UNAVAILABLE", "LIMIT", "BUSY",
    "STALE", "RATE_LIMIT", "DENIED", "TIMEOUT", "WRITE_FAILED"))


def _safe_error(exc):
    code = str(exc) if isinstance(exc, TransportError) else "UNAVAILABLE"
    return code if code in SAFE_ERRORS else "DENIED"


class HostRuntime:
    def __init__(self, client, input_fd=0, output_fd=1, *, authenticate=None, pair=None):
        self.client = client
        self.authenticate = authenticate
        self.pair = pair
        self.input_fd = input_fd
        self.output_fd = output_fd
        self.loop = GLib.MainLoop()
        self.buffer = bytearray()
        self.length = None
        self.watch = self.deadline = self.partial_deadline = 0
        self.subscriptions = []
        self.tasks = {}
        self.connected = self.closed = False
        self.max_active = 0
        self.result = 0

    def _remove(self, attr):
        source = getattr(self, attr)
        setattr(self, attr, 0)
        if source:
            GLib.source_remove(source)

    def _arm(self, milliseconds):
        self._remove("deadline")
        def expire():
            self.deadline = 0
            self._stop()
            return GLib.SOURCE_REMOVE
        self.deadline = GLib.timeout_add(milliseconds, expire)

    def _arm_partial(self):
        if self.partial_deadline:
            return
        def expire():
            self.partial_deadline = 0
            self._fail("TIMEOUT")
            return GLib.SOURCE_REMOVE
        self.partial_deadline = GLib.timeout_add(2000, expire)

    def _send(self, value):
        raw = encode(value)
        pending = memoryview(HEADER.pack(len(raw)) + raw)
        until = time.monotonic() + 1
        while pending:
            try:
                n = os.write(self.output_fd, pending)
            except BlockingIOError:
                remaining = until - time.monotonic()
                if remaining <= 0 or not select.select([], [self.output_fd], [], remaining)[1]:
                    raise TransportError("WRITE_FAILED")
                continue
            if n <= 0:
                raise TransportError("WRITE_FAILED")
            pending = pending[n:]
            if pending and time.monotonic() >= until:
                raise TransportError("WRITE_FAILED")

    def _stop(self):
        self.closed = True
        self.loop.quit()

    def _fail(self, code):
        self.result = 1
        try:
            self._send({"v": 1, "op": "error", "code": code})
        except (OSError, TransportError):
            pass
        self._stop()

    def _owner_changed(self, _bus, _sender, _path, _iface, _signal, params):
        name, old, new = params.unpack()
        if name == BUS and old == self.client.owner and new != old:
            self._fail("OWNER_GONE")

    def _bridge_event(self, _bus, _sender, _path, _iface, _signal, params):
        if not self.connected or self.closed or _sender != self.client.owner or params.get_type_string() != "(s)":
            return
        try:
            value = decode(params.unpack()[0].encode("utf-8"))
        except (TransportError, TypeError, ValueError, UnicodeError):
            return
        session = self.client.session
        if (not session or not integer(value.get("v"), 1, 1)
                or value.get("sessionId") != session["sessionId"]
                or not integer(value.get("epoch"), 1) or value["epoch"] != session["epoch"]):
            return
        if value.get("type") == "revoked":
            self._fail("REVOKED")
        elif value.get("type") == "interval" and "interval-v1" in self.client.features:
            ms = value.get("minIntervalMs")
            if (set(value) != {"v", "type", "sessionId", "epoch", "minIntervalMs"}
                    or type(ms) is not int or ms not in (500, 1000, 2000, 5000)):
                self._fail("INVALID")
                return
            # No session identity, extra grant, ACK or idle lease renewal.
            try:
                self._send({"v": 1, "op": "interval", "minIntervalMs": ms})
            except (OSError, TransportError):
                self._stop()

    def _subscribe(self):
        # The sender filter uses the unique authenticated owner, not a
        # browser-provided name. No periodic D-Bus calls while waiting.
        bus = self.client.bus
        self.subscriptions.append(bus.signal_subscribe(
            "org.freedesktop.DBus", "org.freedesktop.DBus",
            "NameOwnerChanged", "/org/freedesktop/DBus", BUS,
            0, self._owner_changed))
        self.subscriptions.append(bus.signal_subscribe(
            self.client.owner, IFACE, "BridgeEvent", PATH, None, 0, self._bridge_event))
        # Recheck after installing the match rule to close the registration race.
        if self.client._resolve() != self.client.owner:
            raise TransportError("OWNER_GONE")

    def _dispatch(self, frame):
        if type(frame.get("v")) is not int or frame["v"] != 1:
            raise TransportError("INVALID")
        op = frame.get("op")
        if not self.connected:
            updates = False
            if self.authenticate is not None:
                if op == "pair" and set(frame) == {"v", "op", "code"} and self.pair is not None:
                    result = self.pair(frame["code"])
                    self._send({"v": 1, "op": "paired", **result})
                    self._stop()
                    return
                updates = frame.get("features") == ["interval-v1"]
                keys = {"v", "op", "token", "features"} if updates else {"v", "op", "token"}
                if op != "connect" or set(frame) != keys:
                    raise TransportError("FORBIDDEN")
                self.client = self.authenticate(frame["token"])
            elif set(frame) != {"v", "op"} or op != "connect":
                raise TransportError("FORBIDDEN")
            info = self.client.connect(interval_updates=updates, before_register=self._subscribe)
            self.connected = True
            self.max_active = info["maxActive"]
            self._send({"v": 1, "op": "connected", **info})
            self._arm(10000)
        elif op == "close" and set(frame) == {"v", "op"}:
            self._send({"v": 1, "op": "closed"})
            self._stop()
        elif op == "page-preview" and set(frame) == {"v","op","data"}:
            reply=self.client.preview_page(frame["data"])
            self._send({"v":1,"op":"page-accepted",**reply})
            self._arm(reply["expiresInMs"])
        elif op == "snapshot" and set(frame) == {"v", "op", "data"}:
            raw=frame["data"]
            path=None
            if isinstance(raw,dict) and "matchPath" in raw:
                if "match-v1" not in self.client.features:raise TransportError("FORBIDDEN")
                path=raw["matchPath"]
                if not isinstance(path,str) or len(path)>4096:raise TransportError("INVALID")
                raw={k:v for k,v in raw.items() if k!="matchPath"}
            value = snapshot_fields(raw)
            identity, state = value["activityId"], value["state"]
            if identity not in self.tasks and state not in TERMINAL and len(self.tasks) >= self.max_active:
                raise TransportError("LIMIT")
            reply = self.client.submit(value,path)
            if state in TERMINAL:
                self.tasks.pop(identity, None)
            else:
                self.tasks[identity] = state
            self._send({"v": 1, "op": "accepted", **reply})
            if not self.tasks:
                # Short bounded tail permits a batch containing another task.
                # Browser closes immediately when idle; no periodic heartbeat.
                self._arm(500)
            else:
                self._arm(30000 if "running" in self.tasks.values() else 15000)
        else:
            raise TransportError("INVALID")

    def _read_ready(self, _fd, condition):
        try:
            if condition & (GLib.IOCondition.ERR | GLib.IOCondition.NVAL):
                raise TransportError("UNAVAILABLE")
            try:
                chunk = os.read(self.input_fd, 4096)
            except BlockingIOError:
                return GLib.SOURCE_CONTINUE
            if not chunk:
                if self.buffer or self.length is not None:
                    raise TransportError("TRUNCATED")
                self._stop()
            else:
                self.buffer.extend(chunk)
                while not self.closed:
                    if self.length is None:
                        if len(self.buffer) < HEADER.size:
                            break
                        self.length = HEADER.unpack(self.buffer[:HEADER.size])[0]
                        del self.buffer[:HEADER.size]
                        if not 0 < self.length <= MAX_FRAME:
                            raise TransportError("TOO_LARGE")
                    if len(self.buffer) < self.length:
                        break
                    frame = decode(bytes(self.buffer[:self.length]))
                    del self.buffer[:self.length]
                    self.length = None
                    self._remove("partial_deadline")
                    self._dispatch(frame)
                if self.buffer or self.length is not None:
                    if not self.closed:
                        self._arm_partial()
        except (OSError, TransportError) as exc:
            self._fail(_safe_error(exc))
        except Exception:
            self._fail("UNAVAILABLE")
        if self.closed:
            self.watch = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def run(self):
        try:
            os.set_blocking(self.input_fd, False)
            os.set_blocking(self.output_fd, False)
            self.watch = GLib.io_add_watch(self.input_fd, GLib.PRIORITY_DEFAULT,
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR |
                GLib.IOCondition.NVAL, self._read_ready)
            self._arm(5000)
            self.loop.run()
            return self.result
        finally:
            self.closed = True
            self._remove("watch")
            self._remove("deadline")
            self._remove("partial_deadline")
            for sub in self.subscriptions:
                self.client.bus.signal_unsubscribe(sub)
            self.subscriptions.clear()
            self.tasks.clear()
            self.buffer.clear()
            if self.client is not None:
                self.client.close()


def run_host(argv, allowed_origin, client_factory, input_fd=0, output_fd=1):
    """Reject before constructing a client, and never accept pairing data on stdin."""
    if not origin_allowed(argv, allowed_origin):
        return 1
    return HostRuntime(client_factory(), input_fd, output_fd).run()


def run_paired_host(argv, allowed_origin, adapter, pairing, client_factory, input_fd=0, output_fd=1):
    """Internal launcher boundary: channel and origin MUST come from a
    verified installed manifest, never from an incoming browser frame.
    """
    if not origin_allowed(argv, allowed_origin):
        return 1
    from liquid_island.policy import PolicyError
    def authorize(token):
        try:
            grant = pairing.authorize(adapter, allowed_origin, token)
        except (PolicyError, OSError, ValueError, TypeError) as exc:
            raise TransportError("FORBIDDEN") from exc
        return client_factory(grant)
    def pair(code):
        try:
            return pairing.redeem(adapter, allowed_origin, code)
        except (PolicyError, OSError, ValueError, TypeError) as exc:
            raise TransportError("FORBIDDEN") from exc
    return HostRuntime(None, input_fd, output_fd, authenticate=authorize, pair=pair).run()
