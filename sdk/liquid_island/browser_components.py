"""Explicit user-level native-host installation for verified native browsers.

No browser discovery claim, package installation, daemon, or automatic grant.
Only the exact files created by this module may be removed. No force repair.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import re
import stat
import sys

from .browser_pairing import BrowserPairing, _identity, FIREFOX_ID
from .policy import PolicyError, GrantStore, acquire_component_lock
from .bridge_policy import unique

ROOT = Path(__file__).resolve().parents[2]
NAME = "io.github.lbg2002.liquid_bridge"
PAGE_NAME = "io.github.lbg2002.liquid_page"
CHANNELS = {"browser.chrome":"google-chrome","browser.chromium":"chromium","browser.edge":"microsoft-edge","browser.firefox":"firefox","page.chrome":"google-chrome-page"}
SOURCES = (
    "sdk/liquid_island/__init__.py", "sdk/liquid_island/client.py", "sdk/liquid_island/bridge.py",
    "sdk/liquid_island/policy.py", "sdk/liquid_island/bridge_policy.py",
    "sdk/liquid_island/bridge_protocol.py", "sdk/liquid_island/browser_pairing.py",
    "sdk/liquid_island/browser_components.py", "integrations/native-host/runtime.py",
    "integrations/native-host/transport.py", "integrations/native-host/match_path.py",
)
MAX_FILE = 1024*1024
NOFOLLOW = os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True)+"\n").encode()


@contextlib.contextmanager
def _directory(path, create=False):
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise PolicyError("Unsafe component directory")
    fd = os.open("/", os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
    try:
        for part in path.parts[1:]:
            try:
                child = os.open(part, os.O_RDONLY|os.O_DIRECTORY|NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o700, dir_fd=fd)
                child = os.open(part, os.O_RDONLY|os.O_DIRECTORY|NOFOLLOW, dir_fd=fd)
            s = os.fstat(child)
            if s.st_uid not in (0, os.getuid()) or (s.st_mode&0o022 and not (s.st_uid==0 and s.st_mode&stat.S_ISVTX)):
                os.close(child)
                raise PolicyError("Unsafe component ancestor")
            os.close(fd)
            fd = child
        if os.fstat(fd).st_uid != os.getuid():
            raise PolicyError("Component directory must be user owned")
        yield fd
    except OSError as exc:
        if isinstance(exc, FileNotFoundError):
            raise
        raise PolicyError("Component directory unavailable") from exc
    finally:
        os.close(fd)


def _read(fd, name):
    try:
        n = os.open(name, os.O_RDONLY|NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PolicyError("Unsafe component file") from exc
    with os.fdopen(n, "rb") as stream:
        s = os.fstat(stream.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_size > MAX_FILE:
            raise PolicyError("Unsafe component file")
        raw = stream.read(MAX_FILE+1)
        if len(raw)>MAX_FILE:
            raise PolicyError("Component too large")
        return raw, stat.S_IMODE(s.st_mode)


def _create(fd, name, raw, mode):
    tmp = ".liquid-" + secrets.token_hex(16)
    try:
        n = os.open(tmp, os.O_WRONLY|os.O_CREAT|os.O_EXCL|NOFOLLOW, mode, dir_fd=fd)
        with os.fdopen(n,"wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # An existing destination (including a symlink) is never replaced.
        os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.fsync(fd)
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass


def _delete(fd, name, expected):
    if _read(fd, name) != expected:
        raise PolicyError("Component changed; no removal")
    os.unlink(name, dir_fd=fd)
    os.fsync(fd)


class BrowserComponents:
    def __init__(self, config=None, root=ROOT, pairing=None, home=None):
        self.config = Path(config if config is not None else os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")
        self.root = Path(root).resolve(strict=True)
        self.home = Path(home if home is not None else Path.home())
        self.pairing = pairing if pairing is not None else BrowserPairing(
            self.config/"liquid-shell/browser-pairing/v1",
            grants=self._grant_store())
        if not self.config.is_absolute() or ".." in self.config.parts:
            raise PolicyError("Invalid configuration root")

    def _grant_store(self):
        from .bridge_policy import BridgeGrantStore
        return BridgeGrantStore(self.config/"liquid-shell/bridge-grants/v1")

    def paths(self, adapter):
        if adapter not in CHANNELS:
            raise PolicyError("Unsupported native browser")
        # Alternative channel/config roots need explicit packaging support.
        custom = os.environ.get("CHROME_CONFIG_HOME") if adapter in ("browser.chrome","page.chrome") else None
        if custom and Path(custom) != self.config:
            raise PolicyError("Custom browser configuration is not supported")
        managed = self.config/"liquid-shell/browser-components/v1"/CHANNELS[adapter]
        manifest = (self.home/".mozilla/native-messaging-hosts" if adapter=="browser.firefox" else self.config/("google-chrome" if adapter=="page.chrome" else CHANNELS[adapter])/"NativeMessagingHosts")/((PAGE_NAME if adapter=="page.chrome" else NAME)+".json")
        return managed, manifest

    def _project_digest(self):
        h = hashlib.sha256()
        for rel in SOURCES:
            path = self.root/rel
            if path.resolve(strict=True) != path:
                raise PolicyError("Symlinked component source")
            with path.open("rb") as stream:
                s = os.fstat(stream.fileno())
                if not stat.S_ISREG(s.st_mode) or s.st_uid not in (0,os.getuid()) or s.st_mode&0o022 or s.st_size>MAX_FILE:
                    raise PolicyError("Untrusted component source")
                data = stream.read(MAX_FILE+1)
            if len(data)>MAX_FILE:
                raise PolicyError("Component source too large")
            h.update(rel.encode()+b"\0"+hashlib.sha256(data).digest())
        return h.hexdigest()

    def _payloads(self, adapter, origin):
        _identity(adapter,origin)
        managed, manifest = self.paths(adapter)
        wrapper = ("#!/usr/bin/python3 -I\nimport sys\nsys.dont_write_bytecode = True\n"
                   +f"sys.path.insert(0, {str(self.root/'sdk')!r})\n"
                   +"from liquid_island.browser_components import launch\n"
                   +f"sys.exit(launch({adapter!r}, {str(self.root)!r}, sys.argv[1:]))\n").encode()
        manifest_raw = _json({"name":PAGE_NAME if adapter=="page.chrome" else NAME,"description":"Liquid Bridge local page preview" if adapter=="page.chrome" else "Liquid Bridge local downloads",
            "path":str(managed/"host"),"type":"stdio",("allowed_extensions" if adapter=="browser.firefox" else "allowed_origins"):[origin]})
        ledger = _json({"v":1,"adapterId":adapter,"origin":origin,
            "manifestHash":_hash(manifest_raw),"wrapperHash":_hash(wrapper),
            "sourceHash":self._project_digest()})
        return managed,manifest,wrapper,manifest_raw,ledger

    def preview(self, adapter, origin):
        managed,manifest,wrapper,raw,ledger = self._payloads(adapter,origin)
        return {"adapterId":adapter,"origin":origin,"manifest":str(manifest),
                "host":str(managed/"host"),"manifestData":json.loads(raw),
                "scope":["pages.preview"] if adapter=="page.chrome" else ["downloads.read"],"requiresNativeVerification":True,
                "createsGrant":False}

    @contextlib.contextmanager
    def _lock(self, managed, create=False):
        with _directory(managed,create) as fd:
            if stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:
                raise PolicyError("Private component directory required")
            lock = os.open(".lock",os.O_RDWR|os.O_CREAT|NOFOLLOW,0o600,dir_fd=fd)
            try:
                s = os.fstat(lock)
                if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=0o600:
                    raise PolicyError("Unsafe component lock")
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                yield fd
            finally:
                os.close(lock)

    def install(self, adapter, origin, *, confirmed=False, native_verified=False):
        if confirmed is not True or native_verified is not True:
            raise PolicyError("Explicit native channel and origin confirmation required")
        managed,manifest,wrapper,raw,ledger = self._payloads(adapter,origin)
        with self._lock(managed,True) as fd, _directory(manifest.parent,True) as md:
            if _read(fd,"host") is not None or _read(fd,"owned.json") is not None or _read(md,manifest.name) is not None:
                raise PolicyError("Existing component; no overwrite")
            created=[]
            try:
                for directory,name,data,mode in ((fd,"host",wrapper,0o700),(fd,"owned.json",ledger,0o600),(md,manifest.name,raw,0o600)):
                    _create(directory,name,data,mode)
                    created.append((directory,name,(data,mode)))
            except BaseException:
                for directory,name,expected in reversed(created):
                    _delete(directory,name,expected)
                raise
        return self.preview(adapter,origin)

    def _owned(self, fd, md, manifest, adapter):
        entry = _read(fd,"owned.json")
        wrapper = _read(fd,"host")
        native = _read(md,manifest.name)
        if not entry or not wrapper or not native or entry[1]!=0o600 or wrapper[1]!=0o700 or native[1]!=0o600:
            raise PolicyError("Incomplete or modified component")
        try:
            d=json.loads(entry[0],object_pairs_hook=unique)
            if set(d)!={"v","adapterId","origin","manifestHash","wrapperHash","sourceHash"} or d["v"]!=1 or d["adapterId"]!=adapter:
                raise ValueError()
            _identity(adapter,d["origin"])
        except (ValueError,TypeError,KeyError) as exc:
            raise PolicyError("Invalid ownership record") from exc
        if d["manifestHash"]!=_hash(native[0]) or d["wrapperHash"]!=_hash(wrapper[0]):
            raise PolicyError("Component changed; no overwrite")
        return d,entry,wrapper,native

    def verify(self, adapter):
        managed,manifest=self.paths(adapter)
        with _directory(managed) as fd,_directory(manifest.parent) as md:
            if stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:
                raise PolicyError("Private component directory required")
            d,entry,wrapper,native=self._owned(fd,md,manifest,adapter)
            _,_,expected_wrapper,expected_manifest,expected_ledger=self._payloads(adapter,d["origin"])
            if entry[0]!=expected_ledger or wrapper[0]!=expected_wrapper or native[0]!=expected_manifest:
                raise PolicyError("Component source changed; repair required")
            return d["origin"]

    def begin_pairing(self, adapter, *, confirmed=False, match=False):
        if confirmed is not True:
            raise PolicyError("Explicit pairing confirmation required")
        return self.pairing.begin_local(adapter,self.verify(adapter),confirmed=True,match=match)

    def repair(self, adapter, *, confirmed=False):
        """Refresh source integrity only, never rewrite an altered Host/manifest.

        Existing credentials are revoked before trusting the new project source.
        Re-pairing is required. File replacement stays within the locked
        user-owned managed directory, and only touches our ownership ledger.
        """
        if confirmed is not True:
            raise PolicyError("Explicit repair confirmation required")
        managed,manifest=self.paths(adapter)
        with self._lock(managed) as fd,_directory(manifest.parent) as md:
            d,entry,wrapper,native=self._owned(fd,md,manifest,adapter)
            _,_,expected_wrapper,expected_manifest,expected_ledger=self._payloads(adapter,d["origin"])
            if wrapper!=(expected_wrapper,0o700) or native!=(expected_manifest,0o600):
                raise PolicyError("Component paths or format changed; explicit removal required")
            if not isinstance(d["sourceHash"],str) or not re.fullmatch(r"[a-f0-9]{64}",d["sourceHash"]):
                raise PolicyError("Invalid ownership record")
            if entry[0]==expected_ledger:
                return {"changed":False,"requiresPairing":False}
            self.pairing.revoke_adapter_local(adapter,d["origin"],confirmed=True)
            temp=".repair-"+secrets.token_hex(16)
            try:
                _create(fd,temp,expected_ledger,0o600)
                if _read(fd,"owned.json")!=entry or _read(fd,"host")!=wrapper or _read(md,manifest.name)!=native:
                    raise PolicyError("Component changed during repair")
                os.replace(temp,"owned.json",src_dir_fd=fd,dst_dir_fd=fd)
                os.fsync(fd)
            finally:
                try:os.unlink(temp,dir_fd=fd)
                except FileNotFoundError:pass
            return {"changed":True,"requiresPairing":True}

    def remove(self, adapter, *, confirmed=False):
        if confirmed is not True:
            raise PolicyError("Explicit removal confirmation required")
        managed,manifest=self.paths(adapter)
        with self._lock(managed) as fd,_directory(manifest.parent) as md:
            d,entry,wrapper,native=self._owned(fd,md,manifest,adapter)
            # Even after an upgrade, remove only digest-matching managed files.
            self.pairing.revoke_adapter_local(adapter,d["origin"],confirmed=True)
            _delete(md,manifest.name,native)
            _delete(fd,"host",wrapper)
            _delete(fd,"owned.json",entry)
        return True


def launch(adapter, root, argv):
    """Fixed wrapper entry. Never log credentials or write stdout diagnostics."""
    fd=None
    try:
        components=BrowserComponents(root=root)
        fd=acquire_component_lock(GrantStore(components.config/'liquid-shell'/'agent-grants'))
        origin=components.verify(adapter)
        managed,_=components.paths(adapter)
        _,manifest=components.paths(adapter)
        expected=[str(manifest),FIREFOX_ID] if adapter=="browser.firefox" else [origin]
        if Path(sys.argv[0]).resolve()!=managed/"host" or argv!=expected:
            return 1
        sys.path.insert(0,str(components.root/"integrations/native-host"))
        from runtime import run_paired_host
        from transport import ReadOnlyClient, Gio
        def client(grant):
            bus=Gio.DBusConnection.new_for_address_sync(
                os.environ["DBUS_SESSION_BUS_ADDRESS"],
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
            return ReadOnlyClient(bus,grant)
        return run_paired_host([origin],origin,adapter,components.pairing,client)
    except Exception:
        return 1
    finally:
        if fd is not None:os.close(fd)
