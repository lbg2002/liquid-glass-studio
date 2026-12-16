"""Owner-confirmed browser pairing; separate per-profile capability token.

No public D-Bus/CLI writer. A trusted manager must show the exact installed
origin/channel and ask for confirmation before begin_local(). The browser
gets only its own random token, never the desktop HMAC grant key.
Same-UID arbitrary code is outside this trust boundary.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time
from .bridge_policy import BridgeGrantStore, HEX32, HEX64, unique
from .policy import PolicyError

ORIGIN = re.compile(r"chrome-extension://[a-p]{32}/\Z")
FIREFOX_ID = "liquid-bridge-downloads@lbg2002.github.io"
ADAPTERS = frozenset(("browser.chrome", "browser.chromium", "browser.edge", "browser.firefox", "page.chrome"))
PENDING_TTL = 120
MAX_PENDING = 8
MAX_BINDINGS = 32
MAX_SCAN = 128


def _identity(adapter, origin):
    if not isinstance(adapter, str) or adapter not in ADAPTERS or not isinstance(origin, str) or not (origin == FIREFOX_ID if adapter == "browser.firefox" else ORIGIN.fullmatch(origin)):
        raise PolicyError("Invalid browser identity")


def _digest(value, pattern):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise PolicyError("Invalid pairing credential")
    return hashlib.sha256(value.encode("ascii")).hexdigest()


class BrowserPairing:
    def __init__(self, directory=None, grants=None, clock=time.time):
        default = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"liquid-shell"/"browser-pairing"/"v1"
        self.files = BridgeGrantStore(directory if directory is not None else default, clock=clock)
        self.grants = grants if grants is not None else BridgeGrantStore(clock=clock)
        self.clock = clock

    def _read(self, fd, name, fields):
        try:
            with os.fdopen(self.files._file(fd, name, os.O_RDONLY), "rb") as stream:
                raw = stream.read(4097)
            if len(raw) > 4096:
                raise ValueError()
            doc = json.loads(raw, object_pairs_hook=unique)
            if isinstance(doc,dict) and "match" in fields and "match" not in doc:
                doc["match"]=False  # legacy pending code is read-only
            if not isinstance(doc, dict) or set(doc) != fields or type(doc.get("v")) is not int or doc["v"] != 1 or ("match" in fields and type(doc["match"]) is not bool):
                raise ValueError()
            _identity(doc["adapterId"], doc["origin"])
            if type(doc["expiresAt"]) is not int:
                raise ValueError()
            return doc
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise PolicyError("Pairing denied") from exc

    def _create(self, fd, name, value):
        # Publish only a fully fsynced file; link() refuses an existing name.
        tmp = ".pair-" + secrets.token_hex(16)
        try:
            with os.fdopen(self.files._file(fd, tmp, os.O_WRONLY|os.O_CREAT|os.O_EXCL), "w") as stream:
                json.dump(value, stream, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.fsync(fd)
        finally:
            try:
                os.unlink(tmp, dir_fd=fd)
            except FileNotFoundError:
                pass

    def _prune_pending(self, fd):
        count = 0
        with os.scandir(fd) as entries:
            for i, entry in enumerate(entries):
                if i >= MAX_SCAN:
                    raise PolicyError("Too many pairing entries")
                name = entry.name
                if not re.fullmatch(r"pending-[a-f0-9]{64}\.json", name):
                    continue
                try:
                    d = self._read(fd, name, {"v","adapterId","origin","expiresAt","match"})
                except PolicyError:
                    # Unknown or modified entries aren't silently overwritten.
                    count += 1
                    continue
                if d["expiresAt"] <= self.clock():
                    os.unlink(name, dir_fd=fd)
                else:
                    count += 1
        return count

    def begin_local(self, adapter, origin, *, confirmed=False, match=False):
        if confirmed is not True:
            raise PolicyError("Explicit local confirmation required")
        _identity(adapter, origin)
        if type(match) is not bool or (adapter=='page.chrome' and match):raise PolicyError('Invalid match consent')
        code = secrets.token_hex(16)
        name = "pending-" + _digest(code, HEX32) + ".json"
        d = {"v":1, "adapterId":adapter, "origin":origin, "expiresAt":int(self.clock())+PENDING_TTL, "match":match}
        with self.files._lock(True) as fd:
            if self._prune_pending(fd) >= MAX_PENDING:
                raise PolicyError("Pairing limit")
            self._create(fd, name, d)
        # Display locally to the user once, never put in logs or command argv.
        return {"code":code, "expiresAt":d["expiresAt"]}

    def redeem(self, adapter, origin, code):
        """Called only by a verified installed Host, after argv/manifest checks."""
        _identity(adapter, origin)
        name = "pending-" + _digest(code, HEX32) + ".json"
        with self.files._lock() as fd:
            d = self._read(fd, name, {"v","adapterId","origin","expiresAt","match"})
            if d["adapterId"] != adapter or d["origin"] != origin or d["expiresAt"] <= self.clock():
                raise PolicyError("Pairing denied")
            count = 0
            with os.scandir(fd) as entries:
                for i, entry in enumerate(entries):
                    if i >= MAX_SCAN:
                        raise PolicyError("Too many pairing entries")
                    if re.fullmatch(r"binding-[a-f0-9]{64}\.json", entry.name):
                        count += 1
            if count >= MAX_BINDINGS:
                raise PolicyError("Pairing limit")
            # Consume once before issuing any authority, including crash/retry.
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
            grant = self.grants.issue_local(adapter, ["pages.preview"] if adapter=="page.chrome" else ["downloads.read","downloads.match"] if d["match"] else ["downloads.read"], confirmed=True)
            token = secrets.token_hex(32)
            binding = {"v":1,"adapterId":adapter,"origin":origin,"profileRef":grant["profileRef"],
                       "generation":grant["generation"],"expiresAt":grant["expiresAt"]}
            try:
                self._create(fd, "binding-"+_digest(token, HEX64)+".json", binding)
            except BaseException:
                self.grants.revoke_local(grant["profileRef"])
                raise
        return {"token":token,"expiresAt":binding["expiresAt"]}

    def authorize(self, adapter, origin, token):
        _identity(adapter, origin)
        name = "binding-" + _digest(token, HEX64) + ".json"
        fields = {"v","adapterId","origin","profileRef","generation","expiresAt"}
        with self.files._dir() as fd:
            b = self._read(fd, name, fields)
        if (b["adapterId"] != adapter or b["origin"] != origin or b["expiresAt"] <= self.clock()
                or not isinstance(b["profileRef"], str) or not HEX32.fullmatch(b["profileRef"])
                or not isinstance(b["generation"], str) or not HEX32.fullmatch(b["generation"])):
            raise PolicyError("Pairing denied")
        # Independent grant check makes even a retained browser token useless
        # after the desktop revokes or rotates the generation.
        return self.grants.authorize(b["profileRef"], adapter, b["generation"], "pages.preview" if adapter=="page.chrome" else "downloads.read")

    def status_local(self, adapter, origin=None):
        """Bounded read-only diagnostic, without exporting credentials or IDs."""
        if adapter not in ADAPTERS:raise PolicyError("Invalid browser adapter")
        if origin is not None:_identity(adapter,origin)
        result={"pending":0,"authorized":0,"expired":0,"invalid":0,"match":0}
        try:self.files.root.lstat()
        except FileNotFoundError:return result
        with self.files._dir() as fd:
            with os.scandir(fd) as entries:
                for i,entry in enumerate(entries):
                    if i>=MAX_SCAN:raise PolicyError("Too many pairing entries")
                    name=entry.name
                    pending=bool(re.fullmatch(r"pending-[a-f0-9]{64}\.json",name))
                    binding=bool(re.fullmatch(r"binding-[a-f0-9]{64}\.json",name))
                    if not (pending or binding):continue
                    fields={"v","adapterId","origin","expiresAt"}
                    fields|={"match"} if pending else {"profileRef","generation"}
                    # Invalid files cannot reliably be attributed to any browser.
                    # Do not report a false clean/authorized status.
                    d=self._read(fd,name,fields)
                    if d["adapterId"]!=adapter or (origin is not None and d["origin"]!=origin):continue
                    if d["expiresAt"]<=self.clock():
                        result["expired"]+=1;continue
                    if pending:
                        result["pending"]+=1;continue
                    try:
                        grant=self.grants.authorize(d["profileRef"],adapter,d["generation"],"pages.preview" if adapter=="page.chrome" else "downloads.read")
                    except PolicyError:
                        result["invalid"]+=1;continue
                    result["authorized"]+=1
                    if "downloads.match" in grant["scopes"]:result["match"]+=1
        return result

    def revoke_local(self, token, *, confirmed=False):
        if confirmed is not True:
            raise PolicyError("Explicit local confirmation required")
        name = "binding-" + _digest(token, HEX64) + ".json"
        with self.files._lock() as fd:
            b = self._read(fd, name, {"v","adapterId","origin","profileRef","generation","expiresAt"})
            # First invalidate authority; even if file cleanup fails, deny.
            self.grants.revoke_local(b["profileRef"])
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
        return True


    def revoke_adapter_local(self, adapter, origin=None, *, confirmed=False):
        """Remove pending codes and bindings for one verified component."""
        if confirmed is not True:
            raise PolicyError("Explicit local confirmation required")
        if origin is None:
            if adapter not in ADAPTERS:
                raise PolicyError("Invalid browser adapter")
        else:
            _identity(adapter, origin)
        try:
            self.files.root.lstat()
        except FileNotFoundError:
            return 0
        with self.files._lock() as fd:
            targets = []
            with os.scandir(fd) as entries:
                for i, entry in enumerate(entries):
                    if i >= MAX_SCAN:
                        raise PolicyError("Too many pairing entries")
                    name = entry.name
                    if re.fullmatch(r"pending-[a-f0-9]{64}\.json", name):
                        fields = {"v","adapterId","origin","expiresAt","match"}
                    elif re.fullmatch(r"binding-[a-f0-9]{64}\.json", name):
                        fields = {"v","adapterId","origin","profileRef","generation","expiresAt"}
                    else:
                        continue
                    # Refuse malformed records rather than guessing ownership.
                    doc = self._read(fd, name, fields)
                    if doc["adapterId"] == adapter and (origin is None or doc["origin"] == origin):
                        targets.append((name, doc.get("profileRef")))
            for name, profile in targets:
                if profile is not None:
                    self.grants.revoke_local(profile)
                os.unlink(name, dir_fd=fd)
            os.fsync(fd)
            return len(targets)
