"""Stock wpa_supplicant 2.11 known-credential P2P client, experimental.
No system bus lookup, no daemon startup, no interface/network modification
by import. The only tested transport is a private synthetic D-Bus service.
A future privileged owner must supply an independently verified exclusive
daemon and interface lease (not NetworkManager's shared supplicant).
"""
import hashlib
import re
import time
from contextlib import contextmanager,ExitStack

BUS="fi.w1.wpa_supplicant1"
BASE="/fi/w1/wpa_supplicant1"
DEVICE=BUS+".Interface.P2PDevice"
IFACE=BUS+".Interface"
BSS=BUS+".BSS"
GROUP=BUS+".Group"
DBUS="org.freedesktop.DBus"
DBUS_PATH="/org/freedesktop/DBus"

class Blocked(Exception):
    """Fixed diagnostic categories; no D-Bus details/addresses/credentials."""
    pass

def require(ok,code):
    if not ok:raise Blocked(code)

def mac(value):
    if isinstance(value,str):
        require(re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}",value),"MacInvalid")
        value=bytes.fromhex(value.replace(":",""))
    require(type(value) is bytes and len(value)==6 and not value[0]&1 and
        value not in (bytes(6),bytes([2,0,0,0,0,0])),"MacInvalid")
    return value

def mac_text(value):
    return ":".join(f"{x:02x}" for x in mac(value))

def valid_frequency(f):
    return type(f) is int and (
        f==2484 or 2412<=f<=2472 and (f-2412)%5==0 or
        5180<=f<=5320 and (f-5180)%20==0 or
        5500<=f<=5720 and (f-5500)%20==0 or
        5745<=f<=5885 and (f-5745)%20==0)

def valid_ssid(ssid):
    # Exact authorized UTF8 bytes; never infer or normalize another network name.
    return type(ssid) is bytes and 9<=len(ssid)<=32 and ssid.startswith(b"DIRECT-") and all(
        chr(x).isascii() and chr(x).isalnum() for x in ssid[7:9]) and not any(x<32 or x==127 for x in ssid)

def derive_psk(ssid,psk):
    # WPA2's standardized 32-byte key. The passphrase (8..63 ASCII) and
    # raw 64-hex PSK are distinct forms; never decode the former as Base64.
    require(valid_ssid(ssid) and type(psk) is str and psk.isascii(),"CredentialInvalid")
    if len(psk)==64:
        require(re.fullmatch(r"[0-9A-Fa-f]{64}",psk),"CredentialInvalid")
        return bytearray.fromhex(psk)
    require(8<=len(psk)<=63 and all(32<=ord(c)<=126 for c in psk),"CredentialInvalid")
    return bytearray(hashlib.pbkdf2_hmac("sha1",psk.encode("ascii"),ssid,4096,32))

def p2p_owner_evidence(ies,go_device,ssid):
    """Standard P2P vendor IE (WFA OUI type 9), bounded attribute parsing.
    Require explicit GO capability and advertised Device ID/Device Info/Group
    ID; never infer GO Device Address from BSSID, vendor name or MAC prefix.
    """
    try:
        go_device=mac(go_device)
        require(type(ies) is bytes and len(ies)<=4096,"P2pIeInvalid")
        fragments=[];i=0
        while i<len(ies):
            require(i+2<=len(ies),"P2pIeInvalid")
            code,length=ies[i],ies[i+1];i+=2
            require(i+length<=len(ies),"P2pIeInvalid")
            v=ies[i:i+length];i+=length
            if code==221 and v.startswith(bytes.fromhex("506f9a09")):fragments.append(v[4:])
        data=b"".join(fragments)
        require(data,"P2pIeMissing")
        i=0;owner=False;identity=False;seen=set()
        while i<len(data):
            require(i+3<=len(data),"P2pIeInvalid")
            code=data[i];n=int.from_bytes(data[i+1:i+3],"little");i+=3
            require(i+n<=len(data),"P2pIeInvalid")
            v=data[i:i+n];i+=n
            if code not in (2,3,13,15):continue
            require(code not in seen,"P2pIeDuplicate")
            seen.add(code)
            if code==2:
                require(n==2,"P2pIeInvalid")
                owner=bool(v[1]&1)
            elif code==3:
                require(n==6 and v==go_device,"P2pGoDeviceMismatch")
                identity=True
            elif code==13:
                require(n>=17 and v[:6]==go_device,"P2pGoDeviceMismatch")
                # DeviceInfo contains primary type and count of secondary
                # types; make sure the known fixed part is complete.
                require(n>=17+8*v[16],"P2pIeInvalid")
                identity=True
            elif code==15:
                require(n==6+len(ssid) and v[:6]==go_device and v[6:]==ssid,"P2pGroupIdMismatch")
                identity=True
        require(owner and identity,"P2pGoEvidenceMissing")
        return True
    except Blocked:
        return False

class Wire:
    """Exact GDBus call wire for an already supplied dedicated private bus.
    A separate resource owner must independently verify the lease before
    every call, including that the bus/daemon is NOT system shared and
    update_config=0 with no PSK-bearing file paths. Never opens the system bus.
    """
    def __init__(self,conn,owner,lease):
        from gi.repository import Gio,GLib
        self.conn,self.owner,self.lease=conn,owner,lease
        self.G,self.Gio=GLib,Gio
        require(isinstance(owner,str) and owner.startswith(":") and lease.valid(),"ExclusiveLeaseRequired")
    def _call(self,owner,path,interface,method,body,timeout=2000):
        return self.conn.call_sync(owner,path,interface,method,body,None,
            self.Gio.DBusCallFlags.NO_AUTO_START,timeout,None).unpack()
    def check(self):
        try:
            require(self.lease.valid(),"ExclusiveLeaseLost")
            actual=self._call(DBUS,DBUS_PATH,DBUS,"GetNameOwner",self.G.Variant("(s)",(BUS,)))[0]
            require(actual==self.owner,"SupplicantOwnerChanged")
        except Blocked:raise
        except Exception:raise Blocked("SupplicantOwnerUnavailable") from None
    def call(self,path,method,signature,values,iface=DEVICE):
        self.check()
        try:return self._call(self.owner,path,iface,method,self.G.Variant(signature,values))
        except Exception:raise Blocked("SupplicantCallFailed") from None
    def props(self,path,iface,key):
        self.check()
        try:return self._call(self.owner,path,DBUS+".Properties","Get",self.G.Variant("(ss)",(iface,key)))[0]
        except Exception:raise Blocked("SupplicantPropertyUnavailable") from None
    @contextmanager
    def group_events(self,parent):
        self.check()
        context=self.G.MainContext.new()
        context.push_thread_default()
        state={"event":None,"failed":False}
        sub=0
        try:
            def signal(_bus,sender,object_path,interface,name,parameters):
                if sender!=self.owner or object_path!=parent or interface!=DEVICE:return
                if name=="GroupStarted":
                    try:
                        d=parameters.get_child_value(0)
                        # Read only the three documented fields, never unpack
                        # optional address/secret properties from signals.
                        vals={}
                        for k,t in (("role","s"),("interface_object","o"),("group_object","o")):
                            value=d.lookup_value(k,self.G.VariantType.new(t))
                            if value is None:raise Blocked("GroupSignalMalformed")
                            vals[k]=value.unpack()
                        if state["event"] is not None:raise Blocked("GroupSignalDuplicate")
                        state["event"]=vals
                    except Exception:state["failed"]=True
                elif name in ("GroupFormationFailure","GONegotiationFailure","GroupFinished"):
                    state["failed"]=True
            sub=self.conn.signal_subscribe(self.owner,DEVICE,None,parent,None,self.Gio.DBusSignalFlags.NONE,signal)
            def wait(owner,requested,deadline):
                require(owner==self.owner and requested==parent,"GroupSignalScopeMismatch")
                timer=self.G.timeout_source_new(max(1,int((deadline-time.monotonic())*1000)))
                timer.set_callback(lambda *_:False)
                timer.attach(context)
                try:
                    while state["event"] is None and not state["failed"] and time.monotonic()<deadline:
                        self.check()
                        context.iteration(True)
                    # Drain already queued duplicate/failure signal, bounded.
                    for _ in range(16):
                        if not context.pending():break
                        context.iteration(False)
                    require(not state["failed"],"GroupSignalFailure")
                    require(state["event"] is not None and time.monotonic()<deadline,"GroupStartTimeout")
                    return state["event"]
                finally:timer.destroy()
            yield wait
        finally:
            if sub:self.conn.signal_unsubscribe(sub)
            context.pop_thread_default()
    def variant(self,signature,value):
        return self.G.Variant(signature,value)

def exact_interface(path):
    return isinstance(path,str) and re.fullmatch(BASE+r"/Interfaces/[0-9]+",path) is not None

def exact_persistent(path,parent):
    return isinstance(path,str) and re.fullmatch(re.escape(parent)+r"/PersistentGroups/[0-9]+",path) is not None

def exact_group(path,iface,ssid=None):
    # 2.11 wpas_dbus_get_group_obj_path embeds the two standard DIRECT-xy
    # characters, not a numeric object counter. Never output this path.
    if not isinstance(path,str) or not re.fullmatch(re.escape(iface)+r"/Groups/[A-Za-z0-9]{2}",path):
        return False
    return ssid is None or path.rsplit("/",1)[1]==ssid[7:9].decode("ascii")

def find_bss(wire,parent,ssid,go_device,frequency):
    # Caller has separately authorized directed scan; only already observed
    # BSS objects from exclusive private daemon are read here.
    candidates=[]
    paths=wire.props(parent,IFACE,"BSSs")
    require(type(paths) is list and len(paths)<=128,"BssListInvalid")
    for p in paths:
        require(re.fullmatch(re.escape(parent)+r"/BSSs/[0-9]+",p),"BssPathInvalid")
        if bytes(wire.props(p,BSS,"SSID"))!=ssid:continue
        if wire.props(p,BSS,"Frequency")!=frequency:continue
        age=wire.props(p,BSS,"Age")
        if type(age) is not int or not 0<=age<5:continue
        addr=mac(bytes(wire.props(p,BSS,"BSSID")))
        if p2p_owner_evidence(bytes(wire.props(p,BSS,"IEs")),go_device,ssid):
            candidates.append((p,addr))
    require(len(candidates)==1,"P2pGoCandidateNotUnique")
    return candidates[0]

@contextmanager
def join_known_group(*,armed,wire,parent,ssid,psk,go_device,frequency,deadline,wait_group=None):
    """Protocol operation only. No WLAN resource creation or DHCP.
    Dedicated lease is one-shot and MUST terminate its own daemon after
    rollback, even if a D-Bus method timed out before returning its path.
    """
    require(armed is True and wire.lease.valid(),"ExclusiveLeaseRequired")
    require(exact_interface(parent) and valid_ssid(ssid) and valid_frequency(frequency),"ParametersInvalid")
    require((wait_group is None or callable(wait_group)) and time.monotonic()<deadline<=time.monotonic()+60,"DeadlineInvalid")
    go_device=mac(go_device)
    scope_started=False
    try:
        with ExitStack() as events:
            if wait_group is None:wait_group=events.enter_context(wire.group_events(parent))
            scope_started=True
            with _join_scope(wire,parent,ssid,psk,go_device,frequency,deadline,wait_group) as iface:
                yield iface
    finally:
        # Failure installing a signal watch occurs before _join_scope owns
        # the transaction. The exclusive lease must still be destroyed.
        if not scope_started:require(wire.lease.destroy(),"ExclusiveCleanupUnverified")

@contextmanager
def _join_scope(wire,parent,ssid,psk,go_device,frequency,deadline,wait_group):
    key=None;owned=None;group_iface=None;group=None;started=False
    try:
        wire.check()
        require(wire.props(parent,DEVICE,"Role")=="device","P2pInterfaceBusy")
        require(wire.props(parent,DEVICE,"PersistentGroups")==[],"P2pExistingPersistentGroup")
        _,go_bssid=find_bss(wire,parent,ssid,go_device,frequency)
        key=derive_psk(ssid,psk)
        v=wire.variant
        # All credentials only in private D-Bus memory. D-Bus byte arrays are
        # converted to exact hex by set_network_properties (2.11 C source).
        # bssid is GO P2P Device Address in persistent metadata; go_bssid
        # below pins the actual group interface MAC. mode integer 0 = client.
        owned,=wire.call(parent,"AddPersistentGroup","(a{sv})",({
            "bssid":v("s",mac_text(go_device)),"ssid":v("ay",ssid),"psk":v("ay",bytes(key)),
            "mode":v("i",0),"key_mgmt":v("s","WPA-PSK"),"proto":v("s","RSN"),
            "pairwise":v("s","CCMP"),"group":v("s","CCMP")},))
        require(exact_persistent(owned,parent),"PersistentPathMismatch")
        key[:]=bytes(len(key));key=None
        require(wire.props(parent,DEVICE,"PersistentGroups")==[owned],"PersistentOwnershipMismatch")
        require(find_bss(wire,parent,ssid,go_device,frequency)[1]==go_bssid,"P2pCandidateChanged")
        started=True
        wire.call(parent,"GroupAdd","(a{sv})",({
            "persistent":v("b",False),"persistent_group_object":v("o",owned),
            "go_bssid":v("s",mac_text(go_bssid)),"frequency":v("i",frequency),
            "retry_limit":v("i",1),"allow_6ghz":v("b",False)},))
        # wait_group must consume the exact owner's GroupStarted from the
        # parent interface, installed before sending GroupAdd. Only role/path
        # are used; no passphrase, peer data or IP addresses requested.
        event=wait_group(wire.owner,parent,deadline)
        require(isinstance(event,dict) and event.get("role")=="client","GroupRoleMismatch")
        group_iface=event.get("interface_object")
        group=event.get("group_object")
        require(exact_interface(group_iface) and exact_group(group,group_iface,ssid),"GroupPathMismatch")
        require(group_iface!=parent and wire.lease.owns_group(group_iface),"GroupInterfaceNotOwned")
        require(wire.props(group_iface,DEVICE,"Group")==group and
                wire.props(group,GROUP,"Role")=="client" and bytes(wire.props(group,GROUP,"SSID"))==ssid and
                bytes(wire.props(group,GROUP,"BSSID"))==go_bssid and
                wire.props(group,GROUP,"Frequency")==frequency,"GroupIdentityMismatch")
        require(wire.props(group_iface,IFACE,"State")=="completed","GroupAssociationIncomplete")
        require(wire.lease.valid() and time.monotonic()<deadline,"ExclusiveLeaseLost")
        # Callers may create separately fenced IP lease only after this proof.
        yield group_iface
    finally:
        if key is not None:key[:]=bytes(len(key))
        # Never act on a foreign group or arbitrary path. Dedicated daemon
        # teardown is the authoritative recovery if any call was incomplete.
        if group_iface is not None and exact_interface(group_iface) and wire.lease.valid() and wire.lease.owns_group(group_iface):
            try:wire.call(group_iface,"Disconnect","()",())
            except Blocked:pass
        elif started and wire.lease.valid():
            try:wire.call(parent,"Cancel","()",())
            except Blocked:pass
        if owned is not None and exact_persistent(owned,parent) and wire.lease.valid():
            try:
                if owned in wire.props(parent,DEVICE,"PersistentGroups"):
                    wire.call(parent,"RemovePersistentGroup","(o)",(owned,))
            except Blocked:pass
        # The separately authorized lease MUST kill only its own daemon,
        # drop any additional in-memory group record and restore owned radio.
        require(wire.lease.destroy(),"ExclusiveCleanupUnverified")
