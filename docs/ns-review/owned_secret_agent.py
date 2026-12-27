"""One-session NM SecretAgent. Import is inert. No files, scans or networking.
Only callers of the separately authorized trial may register this object on
their existing private NM D-Bus connection. Same process/connection as activation
is required for NM agent selection priority; no other agents are modified.
"""
import os
import re
import threading
import time
import uuid

NM="org.freedesktop.NetworkManager"
AGENT=NM+".SecretAgent"
MANAGER=NM+".AgentManager"
AGENT_PATH="/org/freedesktop/NetworkManager/SecretAgent"
MANAGER_PATH="/org/freedesktop/NetworkManager/AgentManager"
DBUS="org.freedesktop.DBus"
DBUS_PATH="/org/freedesktop/DBus"
WIFI="802-11-wireless"
SEC="802-11-wireless-security"
XML="""<node><interface name="org.freedesktop.NetworkManager.SecretAgent">
<method name="GetSecrets"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="u" direction="in"/><arg type="a{sa{sv}}" direction="out"/></method>
<method name="CancelGetSecrets"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="SaveSecrets"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/></method>
<method name="DeleteSecrets"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/></method>
</interface></node>"""
class AgentFailure(Exception):
    """Fixed error category only; no request data."""
    def __init__(self,code):
        self.code=code
        super().__init__(code)

def need(condition,code="UserCanceled"):
    if not condition:raise AgentFailure(code)

def exact_mac(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}",value):
        return None
    raw=bytes.fromhex(value.replace(":",""))
    return raw if raw!=bytes(6) and not raw[0]&1 and raw!=bytes([2,0,0,0,0,0]) else None

def good_profile_path(path):
    return isinstance(path,str) and re.fullmatch(r"/org/freedesktop/NetworkManager/Settings/[0-9]+",path) is not None

class Policy:
    """Own UUID + AP and one initial user-requested secret request. No storage."""
    def __init__(self,*,armed,owner,ident,ssid,bssid,psk,deadline,local_mac=None):
        need(armed is True and isinstance(owner,str) and owner.startswith(":"),"PermissionDenied")
        try: parsed=uuid.UUID(ident)
        except (ValueError,TypeError,AttributeError):raise AgentFailure("InvalidConnection") from None
        need(parsed.version==4 and str(parsed)==ident,"InvalidConnection")
        need(type(ssid) is bytes and 1<=len(ssid)<=32,"InvalidConnection")
        need(type(bssid) is bytes and len(bssid)==6 and not bssid[0]&1 and bssid!=bytes(6),"InvalidConnection")
        need(type(psk) is str and 8<=len(psk)<=64 and psk.isascii() and all(32<=ord(c)<=126 for c in psk)
             and (len(psk)!=64 or bool(re.fullmatch(r"[0-9A-Fa-f]{64}",psk))),"InvalidConnection")
        need(type(deadline) in (float,int) and time.monotonic()<deadline<=time.monotonic()+90,"InvalidConnection")
        self.owner,self.ident,self.ssid,self.bssid=owner,ident,ssid,bssid
        self.local_mac=exact_mac(local_mac) if local_mac is not None else None
        need(local_mac is None or self.local_mac is not None,"InvalidConnection")
        self._secret=bytearray(psk,"ascii")
        self.deadline=deadline
        self.path=None
        self.served=False
        self.reply_sent=False
        self.phase="NotRequested"
        self.reason="None"
        self.save_discarded=False
        self.revoked=False
        self.lock=threading.RLock()

    def _auth(self,sender):
        need(sender==self.owner,"PermissionDenied")

    def _check_path(self,path):
        need(good_profile_path(path))
        if self.path is None:self.path=path
        else:need(self.path==path)

    def _clear(self):
        self._secret[:]=bytes(len(self._secret))
        self._secret.clear()

    def revoke(self):
        with self.lock:
            self.revoked=True
            self._clear()

    def _deny(self,reason):
        self.phase="Rejected"
        self.reason=reason
        self.revoke()
        raise AgentFailure("UserCanceled")

    def _check(self,condition,reason):
        if not condition:self._deny(reason)

    def response_sent(self):
        with self.lock:
            if self.served and not self.revoked:
                self.reply_sent=True
                self.phase="ReplySent"
                self.reason="None"

    def callback_error(self,reason="CallbackError"):
        with self.lock:
            self.phase="Rejected"
            self.reason=reason
            self.revoke()

    def diagnostics(self):
        # Only fixed internal enums/booleans, never request fields.
        with self.lock:
            return self.phase,self.reason,self.save_discarded

    def confirm_path(self,path):
        # AddAndActivateConnection2 may return after the initial callback.
        # Match the actual returned path against the one bound by the
        # uniquely authorized request, rejecting any discrepancy.
        with self.lock:
            try:self._check_path(path)
            except AgentFailure:
                self.callback_error("PathMismatch")
                raise

    def select(self,sender,ident,path,setting,hints,flags,*,ssid,bssid,keymgmt,secret_flags,profile_type,autoconnect,has_secret,rsn,assigned_mac=None):
        with self.lock:
            self._auth(sender)
            # Never cancel unrelated profile actions; let ordinary agents serve
            # them. Never inspect or unpack any secret contents.
            need(ident==self.ident,"NoSecrets")
            try:
                self.phase="Requested"
                try:self._check_path(path)
                except AgentFailure:self._deny("PathMismatch")
                self._check(not self.served,"Replay")
                self._check(not self.revoked,"Revoked")
                self._check(time.monotonic()<self.deadline,"Expired")
                self._check(setting==SEC,"SettingMismatch")
                self._check(not hints or hints==["psk"],"HintsMismatch")
                if flags!=5:
                    if flags&2:self._deny("RequestNew")
                    if flags&8:self._deny("WpsRequest")
                    if flags==4:self._deny("UserOnlyRequest")
                    if flags==1:self._deny("InteractionOnlyRequest")
                    self._deny("RequestFlagsMismatch")
                self._check(ssid==self.ssid,"SsidMismatch")
                self._check(bssid==self.bssid,"BssidMismatch")
                self._check(self.local_mac is None or exact_mac(assigned_mac)==self.local_mac,"AssignedMacMismatch")
                self._check(keymgmt=="wpa-psk","KeyManagementMismatch")
                self._check(secret_flags==3,"SecretFlagsMismatch")
                self._check(profile_type==WIFI,"ProfileTypeMismatch")
                self._check(autoconnect is False,"AutoconnectMismatch")
                self._check(not has_secret,"UnexpectedSecret")
                self._check(rsn==["rsn"],"RsnMismatch")
                # Return once to this exact D-Bus invocation. Python/GVariant
                # creates transient IPC string copies; no file serialization.
                self.served=True
                return self._secret.decode("ascii")
            except AgentFailure:
                self.revoke()
                raise
            finally:
                if self.served:self._clear()

    def cancel(self,sender,path,setting):
        with self.lock:
            self._auth(sender)
            need(self.path is not None and path==self.path and setting==SEC,"NoSecrets")
            self.phase="Canceled"
            self.reason="CanceledByNm"
            self.revoke()

    def discard(self,sender,ident,path):
        # Owned SaveSecrets acknowledges *discarded*, never persisted. Returning
        # an error would cause NM to try another agent. Foreign Save/Delete
        # returns NoSecrets so normal desktop agents are unaffected.
        with self.lock:
            self._auth(sender)
            need(ident==self.ident,"NoSecrets")
            self._check_path(path)
            # Do not revoke unserved secret here: NM sends an initial
            # no-secret SaveSecrets for the newly created profile.
            self.save_discarded=True
            return

class SecretAgent:
    """GDBus bridge bound to one private bus and its authenticated NM owner.
    Worker runs a dedicated GLib context in the same process; activation remains
    on the same connection so NM prioritizes this agent by caller PID.
    Explicitly start and stop within transaction; no automatic registration.
    """
    def __init__(self,bus,*,armed,ident,ssid,bssid,psk,deadline,expected_nm_uid=0,local_mac=None):
        self.bus=bus
        self.G,self.gio=bus.G,bus.gio
        self.owner=bus.owner
        self.expected_uid=expected_nm_uid
        self.policy=Policy(armed=armed,owner=self.owner,ident=ident,ssid=ssid,bssid=bssid,psk=psk,deadline=deadline,local_mac=local_mac)
        self.ready=threading.Event()
        self.stop_event=threading.Event()
        self.context=None
        self.thread=None
        self.error=False
        self.cleanup_ok=False

    def _daemon(self,method,arg,signature="s"):
        return self.bus.b.call_sync(DBUS,DBUS_PATH,DBUS,method,self.G.Variant("("+signature+")",(arg,)),None,
            self.gio.DBusCallFlags.NO_AUTO_START,2000,None).unpack()[0]

    def _owner_valid(self):
        try:return self._daemon("GetNameOwner",NM)==self.owner and self._daemon("GetConnectionUnixUser",self.owner)==self.expected_uid
        except Exception:return False

    def _error(self,inv,code):
        inv.return_dbus_error(AGENT+"."+code,"Scoped secret request denied")

    def _value(self,settings,section,key,typ):
        group=settings.lookup_value(section,self.G.VariantType.new("a{sv}"))
        if group is None:return None
        val=group.lookup_value(key,self.G.VariantType.new(typ))
        return None if val is None else val.unpack()

    def _uuid(self,settings):
        return self._value(settings,"connection","uuid","s")

    def _has_psk(self,settings):
        group=settings.lookup_value(SEC,self.G.VariantType.new("a{sv}"))
        return group is None or group.lookup_value("psk",None) is not None

    def _method(self,_conn,sender,_path,_iface,method,params,inv):
        try:
            need(sender==self.owner,"PermissionDenied")
            if not self._owner_valid():
                self.policy.callback_error("OwnerInvalid")
                raise AgentFailure("PermissionDenied")
            if method=="GetSecrets":
                settings=params.get_child_value(0)
                ident=self._uuid(settings)
                # Avoid unpacking foreign settings, including system secrets.
                need(ident==self.policy.ident,"NoSecrets")
                path,setting,hints,flags=(params.get_child_value(i).unpack() for i in range(1,5))
                secret=self.policy.select(sender,ident,path,setting,hints,flags,
                    ssid=bytes(self._value(settings,WIFI,"ssid","ay") or []),
                    bssid=bytes(self._value(settings,WIFI,"bssid","ay") or []),
                    assigned_mac=self._value(settings,WIFI,"assigned-mac-address","s"),
                    keymgmt=self._value(settings,SEC,"key-mgmt","s"),
                    secret_flags=self._value(settings,SEC,"psk-flags","u"),
                    profile_type=self._value(settings,"connection","type","s"),
                    autoconnect=self._value(settings,"connection","autoconnect","b"),
                    has_secret=self._has_psk(settings),rsn=self._value(settings,SEC,"proto","as"))
                # GLib serializes only this one PSK in the private authorized
                # D-Bus reply, never to a file or stdout.
                try:
                    inv.return_value(self.G.Variant("(a{sa{sv}})",({SEC:{"psk":self.G.Variant("s",secret)}},)))
                    self.policy.response_sent()
                finally:del secret
            elif method=="CancelGetSecrets":
                path,setting=params.unpack()
                self.policy.cancel(sender,path,setting)
                inv.return_value(self.G.Variant("()",()))
            elif method in ("SaveSecrets","DeleteSecrets"):
                settings=params.get_child_value(0)
                ident=self._uuid(settings)
                need(ident==self.policy.ident,"NoSecrets")
                path=params.get_child_value(1).unpack()
                # No unpack of secrets and no save/delete storage operation.
                self.policy.discard(sender,ident,path)
                inv.return_value(self.G.Variant("()",()))
            else:raise AgentFailure("NoSecrets")
        except AgentFailure as e:self._error(inv,e.code)
        except Exception:
            self.policy.callback_error()
            self._error(inv,"UserCanceled")

    def _owner_changed(self,_conn,_sender,_path,_iface,_signal,params):
        name,old,new=params.unpack()
        if name==NM and old==self.owner and new!=self.owner:
            self.policy.callback_error("OwnerChanged")
            self.stop_event.set()
            self.context.wakeup()

    def _worker(self):
        registered=False
        obj=0
        sub=0
        self.context=self.G.MainContext.new()
        self.context.push_thread_default()
        try:
            need(self._owner_valid(),"PermissionDenied")
            interface=self.Gio_node().interfaces[0]
            obj=self.bus.b.register_object(AGENT_PATH,interface,self._method,None,None)
            need(obj!=0)
            sub=self.bus.b.signal_subscribe(DBUS,DBUS,"NameOwnerChanged",DBUS_PATH,NM,
                self.gio.DBusSignalFlags.NONE,self._owner_changed)
            # Unique identifier for this run, valid agent identifier syntax.
            self.bus.call(MANAGER_PATH,MANAGER,"RegisterWithCapabilities",
                self.G.Variant("(su)",("org.liquidsend.NativeTrial."+self.policy.ident.replace("-",""),0)))
            registered=True
            self.ready.set()
            while not self.stop_event.is_set():
                self.context.iteration(True)
        except Exception:
            self.error=True
            self.policy.revoke()
            self.ready.set()
        finally:
            self.policy.revoke()
            try:
                if self.bus.b.is_closed():
                    # AgentManager.xml: agent automatically unregistered on
                    # private D-Bus disconnect. No calls to any new owner.
                    pass
                elif registered and self._owner_valid():
                    self.bus.call(MANAGER_PATH,MANAGER,"Unregister",self.G.Variant("()",()))
                elif registered:
                    # Owner disappeared; never register with a replacement.
                    # Old service can no longer hold a registration.
                    if self._daemon("NameHasOwner",self.owner):raise AgentFailure("PermissionDenied")
                self.cleanup_ok=True
            except Exception:
                self.cleanup_ok=False
            finally:
                try:
                    if sub:self.bus.b.signal_unsubscribe(sub)
                    if obj:self.bus.b.unregister_object(obj)
                except Exception:
                    if not self.bus.b.is_closed():self.cleanup_ok=False
                finally:self.context.pop_thread_default()

    def Gio_node(self):
        return self.gio.DBusNodeInfo.new_for_xml(XML)

    def start(self):
        need(self.thread is None)
        self.thread=threading.Thread(target=self._worker,name="ns01-private-secret-agent",daemon=True)
        self.thread.start()
        if not self.ready.wait(8) or self.error:
            self.close()
            raise AgentFailure("PermissionDenied")
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self,typ,value,tb):
        # Do not mask the original failure if rollback/activation already
        # failed; the caller separately records cleanup status.
        if not self.close() and typ is None:
            raise AgentFailure("AgentCanceled")
        return False

    def confirm_profile(self,path):
        self.policy.confirm_path(path)

    def diagnostics(self):
        return self.policy.diagnostics()

    def served_once(self):
        with self.policy.lock:
            return self.policy.served and self.policy.reply_sent and not self.policy.revoked and not self.error and time.monotonic()<self.policy.deadline

    def close(self):
        self.policy.revoke()
        self.stop_event.set()
        if self.context is not None:self.context.wakeup()
        if self.thread is not None:self.thread.join(6)
        return self.thread is not None and not self.thread.is_alive() and self.cleanup_ok
