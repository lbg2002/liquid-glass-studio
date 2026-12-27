"""Experimental Linux-only explicit P2P peer connector. Importing does no I/O.
No infrastructure hotspot fallback. Caller supplies authenticated peer/role and
local confirmation; neither device names nor advertisements provide identity.
"""
import ipaddress
import importlib.util
import os
import stat
import json
import re
import socket
import subprocess
from pathlib import Path
import time
import uuid
from contextlib import contextmanager

NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
DEV = NM + ".Device"
AC = NM + ".Connection.Active"


# Only fixed public categories are exposed. Underlying exceptions may contain
# private SSID/IP/profile data and are never printed or included in status.
CODES={
    "GuardFailed","NetworkInputs","TopologySnapshot","RoutePreflight","RoutePriorityConflict",
    "RouteTableBusy","RouteLookupUnavailable","TopologyChanged","PhyUnavailable","PhyUnsupported","PhyDisabled",
    "ApCacheReadFailed","ApNotFound","ApDuplicate","ApSsidMismatch","ApFrequencyMismatch",
    "ApRsnPskMissing","ApSameSsidDifferentBssid","ApDuplicateSsid","ApStale",
    "ApDeviceIdentityUnverified","ApP2pIdentityConflict","ApBssidInvalid",
    "ScanNotAuthorized","ScanRequestFailed",
    "ScanTimeout","ApNotFoundAfterScan","ApFrequencyLockFailed","CheckpointExists",
    "CheckpointCreateFailed","ProfileActivateFailed","ProfileActivationTimeout","ProfileLinkAssociationTimeout","ProfileIpActivationTimeout","LocalMacMismatch","LocalMacUnavailable","ProfileLeaseMismatch",
    "ProfileNotVolatile","ProfileFlagsMismatch","ProfileUnsavedFalse","ProfileFilenameNonEmpty","ProfilePropertiesUnavailable","ProfileSecretAgentApprovalRequired","ProfileSecretAgentRegisterFailed","ProfileSecretAgentPathMismatch","ProfileSecretAgentNotUsed","ProfileSecretAgentCleanupFailed","ProfileRamDirectoryUnsafe","ProfileRamFileUnsafe","ProfileCleanupUnverified","ProfileSecretRequested","ProfileNoSecrets","ProfileSupplicantDisconnect",
    "ProfileSupplicantConfigFailed","ProfileSupplicantFailed","ProfileSupplicantTimeout","ProfileSsidNotFound","ProfileIpConfigFailed","ProfileActivationFailed",
    "DhcpConfigurationMissing","DhcpRouterMissing","DhcpRouterConflict","GatewayCandidateInvalid",
    "RouteFenceFailed","RouteRuleMissing","RouteRuleSelectorMismatch","RouteForeignChange","RouteTableUnsafe","RouteLookupMismatch",
    "SocketConnectFailed","LeaseExpired","RollbackNotVerified","NetworkUnknown","NetworkServiceUnavailable",
    "SocketHandoffFailed","ReceiverProcessFailed",
}
class Refused(Exception):
    def __init__(self, code="GuardFailed"):
        self.code=code if code in CODES else "GuardFailed"
        super().__init__(self.code)


def require(ok,code="GuardFailed"):
    if not ok:raise Refused(code)


@contextmanager
def stage(code):
    try:yield
    except Refused as e:
        if e.code!="GuardFailed":raise
        raise Refused(code) from None
    except Exception:raise Refused(code) from None


class PrivateBus:
    """Private message-bus connection; no shared bus teardown or agent prompts."""
    def __init__(self):
        from gi.repository import Gio, GLib
        self.G = GLib
        self.gio = Gio
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
        self.b = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
            Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        try:
            self.owner = self.b.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "GetNameOwner", GLib.Variant("(s)", (NM,)),
                None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0]
        except BaseException:
            self.close()
            raise

    def close(self):
        self.b.close_sync(None)

    def call(self,path,iface,method,params,*,interactive=False):
        flags=self.gio.DBusCallFlags.NO_AUTO_START
        if interactive:
            # Only owner-approved local checkpoint operations can request
            # the system's ordinary polkit interaction. Never supply secrets
            # or modify policy; all other calls remain noninteractive.
            require(method in ("CheckpointCreate","CheckpointRollback"),"NetworkInputs")
            flags|=self.gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION
        return self.b.call_sync(self.owner,path,iface,method,params,None,flags,
                                15000 if interactive else 3000,None).unpack()

    def prop(self, path, iface, key):
        return self.call(path, "org.freedesktop.DBus.Properties", "Get",
                         self.G.Variant("(ss)", (iface, key)))[0]

    def activate(self, device, peer, address, prefix, ident):
        V = self.G.Variant
        settings = {
            "connection": {"id": V("s","LiquidSend-private"), "uuid": V("s",ident),
                           "type": V("s","wifi-p2p"), "autoconnect": V("b",False)},
            "wifi-p2p": {"peer": V("s",peer)},
            "ipv4": {"method": V("s","manual"), "never-default": V("b",True),
                     "ignore-auto-routes": V("b",True), "ignore-auto-dns": V("b",True),
                     "route-table": V("u", 31901),
                     "address-data": V("aa{sv}",[{"address":V("s",address),"prefix":V("u",prefix)}])},
            "ipv6": {"method":V("s","disabled"),"never-default":V("b",True)},
        }
        return self.call(ROOT,NM,"AddAndActivateConnection2",V("(a{sa{sv}}ooa{sv})",
            (settings,device,"/",{"persist":V("s","volatile"),"bind-activation":V("s","dbus-client")})))[:2]


@contextmanager
def open_session(*, armed=False, device, peer, local_cidr, remote, port, isolation_check,
                 _bus=PrivateBus):
    """isolation_check must independently confirm isolation, unused routing table
    and that NM devices/routes/DNS/VPN baseline remains intact at each call.
    Missing/unknown evidence MUST return False. Only negotiated static IPv4.
    """
    require(armed is True and callable(isolation_check))
    require(re.fullmatch(ROOT + r"/Devices/[0-9]+", device))
    require(re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", peer))
    require(not int(peer[:2],16)&1 and int(peer.replace(":",""),16)!=0)
    local = ipaddress.IPv4Interface(local_cidr)
    target = ipaddress.IPv4Address(remote)
    pool = local.network
    require(16 <= pool.prefixlen <= 30 and any(pool.subnet_of(ipaddress.IPv4Network(block))
        for block in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")))
    require(target in pool and target not in (pool.network_address,pool.broadcast_address,local.ip)
            and local.ip not in (pool.network_address,pool.broadcast_address))
    require(type(port) is int and 0<port<65536 and isolation_check(device,None) is True)
    bus = _bus()
    try:
        p=bus.prop
        # NM_DEVICE_TYPE_WIFI_P2P = 30; NM_DEVICE_STATE_DISCONNECTED = 30.
        require(p(device,DEV,"DeviceType")==30 and p(device,DEV,"State")==30
                and p(device,DEV,"ActiveConnection")=="/")
        before=set(p(ROOT,NM,"ActiveConnections"))
        ident=str(uuid.uuid4())
        require(isolation_check(device,None) is True)
        profile,active=bus.activate(device,peer,str(local.ip),pool.prefixlen,ident)
        require(active not in before)
        def guard():
            require(p(active,AC,"Uuid")==ident and p(active,AC,"Connection")==profile
                    and p(active,AC,"Devices")==[device] and p(device,DEV,"ActiveConnection")==active
                    and p(active,AC,"State")==2 and not p(active,AC,"Default")
                    and not p(active,AC,"Default6") and isolation_check(device,active) is True)
            name=p(device,DEV,"IpInterface")
            require(bool(re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}",name)) and name!="lo")
            return name,socket.if_nametoindex(name)
        end=time.monotonic()+12
        while p(active,AC,"State")==1 and time.monotonic()<end:
            require(isolation_check(device,active) is True)
            time.sleep(.15)
        link=guard()
        live=True
        held=[]
        def connect():
            require(live and guard()==link and len(held)<3)
            s=_connect(link,str(local.ip),str(target),port)
            try:
                require(guard()==link)
                held.append(s)
                return s
            except BaseException:
                s.close()
                raise
        try:
            yield connect
        finally:
            live=False
            for s in held: s.close()
    finally:
        # No guessed paths or teardown of foreign connections; client binding
        # also handles a timeout before receiving the activation reply.
        bus.close()


def _connect(link,local,remote,port):
    name,index=link
    require(socket.if_nametoindex(name)==index)
    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    try:
        s.settimeout(3)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,name.encode("ascii")+b"\0")
        s.setsockopt(socket.SOL_SOCKET,socket.SO_DONTROUTE,1)
        require(s.getsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,16).rstrip(b"\0")==name.encode())
        s.bind((local,0))
        s.connect((remote,port))
        require(s.getpeername()==(remote,port) and s.getsockname()[0]==local
                and socket.if_nametoindex(name)==index)
        return s
    except BaseException:
        s.close()
        raise


_RAM_DIRECTORY="/run/NetworkManager/system-connections"

def _tmpfs_path(path):
    result=subprocess.run(["findmnt","--noheadings","--output","FSTYPE","--target",path],
                          capture_output=True,text=True,timeout=2,check=True)
    return result.stdout.strip()=="tmpfs"

def _runtime_profile_directory():
    # The exact documented v1.54.3 runtime directory; validate each parent
    # without reading directory contents or the profile. All must be root
    # owned, actual directories, and not group/world writable.
    with stage("ProfileRamDirectoryUnsafe"):
        for path in ("/run","/run/NetworkManager",_RAM_DIRECTORY):
            st=os.lstat(path)
            require(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not (st.st_mode&0o022),
                    "ProfileRamDirectoryUnsafe")
        require(_tmpfs_path(_RAM_DIRECTORY),"ProfileRamDirectoryUnsafe")
        return os.lstat(_RAM_DIRECTORY).st_dev

def _runtime_profile_file(filename,ident):
    # Never open/read the secret or any keyfile. The official daemon writes
    # the volatile profile as root 0600 in this exact RAM-backed directory.
    with stage("ProfileRamFileUnsafe"):
        require(filename==_RAM_DIRECTORY+"/LiquidSend-private-station-"+ident+".nmconnection",
                "ProfileRamFileUnsafe")
        device=_runtime_profile_directory()
        st=os.lstat(filename)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o600 and
                st.st_nlink==1 and st.st_dev==device and _tmpfs_path(filename),"ProfileRamFileUnsafe")
        return filename

def _runtime_profile_removed(filename):
    if filename is None:return True
    try:os.lstat(filename)
    except FileNotFoundError:return True
    except OSError:return False
    return False


def _create_secret_agent(bus,**kwargs):
    spec=importlib.util.spec_from_file_location("owner_secret_agent",Path(__file__).with_name("owned_secret_agent.py"))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.SecretAgent(bus,**kwargs)


def _local_station_mac(bus,device):
    # Only selected station, two actual MAC views and interface index.
    with stage("LocalMacUnavailable"):
        name=bus.prop(device,DEV,"Interface")
        require(type(name) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",name),"LocalMacUnavailable")
        index=socket.if_nametoindex(name)
        current=str(bus.prop(device,DEV+".Wireless","HwAddress")).upper()
        sysfs=(Path("/sys/class/net")/name/"address").read_text().strip().upper()
        require(_safe_bssid(current) and current==sysfs and socket.if_nametoindex(name)==index,"LocalMacMismatch")
        return name,index,current


def _station_profile(V, ident, ssid, local_mac=None):
    """Volatile metadata only: a per-session agent supplies the secret.

    AGENT_OWNED|NOT_SAVED means NetworkManager's keyfile serializer must
    omit the PSK; the private agent answers exactly one eligible request.
    """
    cfg={"connection":{"id":V("s","LiquidSend-private-station-"+ident),"uuid":V("s",ident),
              "type":V("s","802-11-wireless"),"autoconnect":V("b",False),"auth-retries":V("i",1)},
             "802-11-wireless":{"ssid":V("ay",ssid),"mode":V("s","infrastructure")},
             "802-11-wireless-security":{"key-mgmt":V("s","wpa-psk"),"proto":V("as",["rsn"]),
              "psk-flags":V("u",3),"wps-method":V("u",1)}, # agent-owned + not saved; never include PSK
             "ipv4":{"method":V("s","auto"),"never-default":V("b",True),
              "ignore-auto-dns":V("b",True),"ignore-auto-routes":V("b",True),"route-table":V("u",31901)},
             "ipv6":{"method":V("s","disabled"),"never-default":V("b",True)}}
    if local_mac is not None:
        require(_safe_bssid(local_mac),"LocalMacMismatch")
        cfg["802-11-wireless"]["assigned-mac-address"]=V("s",local_mac)
    return cfg


def _association_status(b,device,active,secret_since=None,phase=None,agent=None):
    """Only query the selected device while its active connection is ours."""
    p=b.prop
    state=p(active,AC,"State")
    if p(device,DEV,"ActiveConnection")==active:
        ds,reason=p(device,DEV,"StateReason")
        if phase is not None:
            new={40:"Preparing",50:"LinkAssociation",60:"WaitingSecret",70:"IpConfiguration",
                 80:"IpCheck",90:"Secondaries",100:"Activated",120:"Failed"}.get(ds,"Pending")
            if phase[0]!=new:
                phase[0]=new
                print("NETWORK_ASSOCIATION_PHASE="+new,flush=True)
        if ds==60:
            # NM can temporarily enter NEED_AUTH while retrieving the PSK
            # already in its system-owned volatile settings; G11 real logs
            # exhibited this for 1ms. Never supply another password or ask
            # the user. A sustained state is a hard stop.
            if secret_since is None:raise Refused("ProfileSecretRequested")
            now=time.monotonic()
            if secret_since[0] is None:secret_since[0]=now
            budget=4.0 if agent is not None and not agent.served_once() else 1.0
            require(now-secret_since[0]<budget,"ProfileSecretRequested")
            return 1
        if secret_since is not None:secret_since[0]=None
        if ds==120 or state in (3,4):
            codes={5:"ProfileIpConfigFailed",7:"ProfileNoSecrets",8:"ProfileSupplicantDisconnect",
                   9:"ProfileSupplicantConfigFailed",10:"ProfileSupplicantFailed",
                   11:"ProfileSupplicantTimeout",53:"ProfileSsidNotFound"}
            raise Refused(codes.get(reason,"ProfileActivationFailed"))
    require(state in (1,2),"ProfileActivationFailed")
    return state


@contextmanager
def temporary_station(*, armed=False, allow_wifi_interruption=False, device, ssid, psk,
                      ap_path, wired_guard, verify_restored, expected_bssid=None, frequency_mhz=None,route_fence=None,
                      allow_interactive_checkpoint=False,profile_removed=None,allow_private_secret_agent=False,local_mac=None,_bus=PrivateBus,_agent_factory=_create_secret_agent):
    """Separate non-P2P fallback. Explicit opt-in plus wired route guard mandatory.
    Inputs from local user-confirmed session only. Do not supply secrets in argv.
    No saved Wi-Fi profiles edited; checkpoint restricted to the chosen station.
    Yields (open private NM bus, own active path, station device), NOT a stream.
    """
    require(armed is True and allow_wifi_interruption is True)
    require(callable(wired_guard) and callable(verify_restored) and wired_guard() is True)
    require(re.fullmatch(ROOT+r"/Devices/[0-9]+",device) and
            re.fullmatch(ROOT+r"/AccessPoint/[0-9]+",ap_path))
    require(type(ssid) is bytes and 1<=len(ssid)<=32 and type(psk) is str
            and psk.isascii() and 8<=len(psk)<=64 and all(32<=ord(c)<=126 for c in psk)
            and (len(psk)!=64 or bool(re.fullmatch(r"[0-9a-fA-F]{64}",psk))))
    require(allow_private_secret_agent is True,"ProfileSecretAgentApprovalRequired")
    require(_safe_bssid(local_mac),"LocalMacMismatch")
    require(expected_bssid is not None and re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}",expected_bssid),"NetworkInputs")
    _runtime_profile_directory()
    b=_bus()
    checkpoint=None;checkpoint_deadline=None;closed=False;profile=None;ram_filename=None;agent=None
    def checkpoint_call(method,params):
        if allow_interactive_checkpoint:
            return b.call(ROOT,NM,method,params,interactive=True)
        return b.call(ROOT,NM,method,params)
    try:
        p=b.prop
        V=b.G.Variant
        require(p(device,DEV,"DeviceType")==2 and p(device,DEV,"State") in (30,100))
        own_link=_local_station_mac(b,device)
        require(own_link[2]==local_mac,"LocalMacMismatch")
        prior=p(device,DEV,"ActiveConnection")
        prior_uuid=None if prior=="/" else p(prior,AC,"Uuid")
        require(wired_guard() is True and ap_path in p(device,DEV+".Wireless","AccessPoints")
                and bytes(p(ap_path,NM+".AccessPoint","Ssid"))==ssid)
        if expected_bssid is not None:
            require((checked_ap(b,device,ssid,expected_bssid,frequency_mhz) if frequency_mhz is not None
                     else _unique_ap(b,device,ssid,expected_bssid))==ap_path)
        # Refuse an existing checkpoint: rollback may otherwise conflict.
        require(not p(ROOT,NM,"Checkpoints"),"CheckpointExists")
        with stage("CheckpointCreateFailed"):
            checkpoint,=checkpoint_call("CheckpointCreate",V("(aouu)",([device],90,0)))
            checkpoint_deadline=time.monotonic()+90
        print("NETWORK_CHECKPOINT=created",flush=True)
        require(wired_guard() is True and p(device,DEV,"ActiveConnection")==prior)
        ident=str(uuid.uuid4())
        ram_filename=_RAM_DIRECTORY+"/LiquidSend-private-station-"+ident+".nmconnection"
        require(_runtime_profile_removed(ram_filename),"ProfileRamFileUnsafe")
        require(_local_station_mac(b,device)==own_link,"LocalMacMismatch")
        cfg=_station_profile(V,ident,ssid,local_mac)
        print("LOCAL_WIFI_MAC_BINDING=verified",flush=True)
        if expected_bssid is not None:
            cfg["802-11-wireless"]["bssid"]=V("ay",bytes.fromhex(expected_bssid.replace(":","")))
        if route_fence is not None:
            require(route_fence.restored())
            cfg["ipv4"]["routing-rules"]=route_fence.profile_rule(V)
        # The only keeper of the one-session PSK is the scoped same-process
        # secret agent. The profile dictionary never contains the secret.
        with stage("ProfileSecretAgentRegisterFailed"):
            agent=_agent_factory(b,armed=True,ident=ident,ssid=ssid,
                bssid=bytes.fromhex(expected_bssid.replace(":","")),psk=psk,local_mac=local_mac,
                deadline=checkpoint_deadline)
            agent.start()
            psk=None
        print("NETWORK_SECRET_AGENT=registered",flush=True)
        with stage("ProfileActivateFailed"):
            profile,active,_=b.call(ROOT,NM,"AddAndActivateConnection2",V("(a{sa{sv}}ooa{sv})",
               (cfg,device,ap_path,{"persist":V("s","volatile"),"bind-activation":V("s","dbus-client")})))
        with stage("ProfileSecretAgentPathMismatch"):
            agent.confirm_profile(profile)
            if isinstance(wired_guard,LocalFence):
                wired_guard.pending=(ident,profile,active)
        # Verify the returned profile is actually unsaved and volatile.
        # No GetSecrets call, profile dump, or saved profile manipulation.
        with stage("ProfilePropertiesUnavailable"):
            props=NM+".Settings.Connection"
            flags=p(profile,props,"Flags")
            require(type(flags) is int and flags&5==5,"ProfileFlagsMismatch")
            require(p(profile,props,"Unsaved") is True,"ProfileUnsavedFalse")
            returned_name=p(profile,props,"Filename")
            require(returned_name==ram_filename,"ProfileRamFileUnsafe")
            _runtime_profile_file(returned_name,ident)
        print("NETWORK_PROFILE_VOLATILE=verified",flush=True)
        def authorized():
            require(agent.served_once(),"ProfileSecretAgentNotUsed")
            require(_local_station_mac(b,device)==own_link,"LocalMacMismatch")
            require(wired_guard() is True and p(active,AC,"Devices")==[device] and
                    p(active,AC,"Uuid")==ident and p(active,AC,"Connection")==profile and
                    p(device,DEV,"ActiveConnection")==active and p(active,AC,"State")==2 and
                    p(device,DEV+".Wireless","ActiveAccessPoint")==ap_path and
                    not p(active,AC,"Default") and not p(active,AC,"Default6"),"ProfileLeaseMismatch")
            if expected_bssid is not None:
                require((checked_ap(b,device,ssid,expected_bssid,frequency_mhz) if frequency_mhz is not None
                     else _unique_ap(b,device,ssid,expected_bssid))==ap_path)
        end=min(time.monotonic()+30,checkpoint_deadline-52)
        secret_since=[None];phase=["Pending"];agent_logged=False
        with stage("ProfileActivationFailed"):
            while True:
                if agent.served_once() and not agent_logged:
                    print("NETWORK_SECRET_AGENT=served_once",flush=True)
                    agent_logged=True
                status=_association_status(b,device,active,secret_since,phase,agent)
                if status==2:break
                require(wired_guard() is True,"TopologyChanged")
                if phase[0] in ("LinkAssociation","IpConfiguration","IpCheck"):
                    require(_local_station_mac(b,device)==own_link,"LocalMacMismatch")
                if time.monotonic()>=end:
                    code="ProfileIpActivationTimeout" if phase[0] in ("IpConfiguration","IpCheck","Secondaries") else "ProfileLinkAssociationTimeout"
                    if not agent.served_once():code="ProfileSecretAgentNotUsed"
                    raise Refused(code)
                time.sleep(.10)
        authorized.deadline=checkpoint_deadline
        authorized()
        if not agent_logged:print("NETWORK_SECRET_AGENT=served_once",flush=True)
        print("NETWORK_ASSOCIATED=verified",flush=True)
        yield b,active,device,authorized
    except Refused as exc:
        if agent is not None and hasattr(agent,"diagnostics"):
            phase,reason,discarded=agent.diagnostics()
            print("NETWORK_SECRET_AGENT_OUTCOME="+phase+","+reason+","+str(discarded).lower(),flush=True)
        print("NETWORK_TRANSACTION_BLOCKED="+exc.code,flush=True)
        raise
    except Exception:
        print("NETWORK_TRANSACTION_BLOCKED=NetworkUnknown",flush=True)
        raise
    finally:
        try:
            if checkpoint is not None:
                rollback_accepted=False
                try:
                    with stage("RollbackNotVerified"):
                        results,=checkpoint_call("CheckpointRollback",b.G.Variant("(o)",(checkpoint,)))
                        require(results.get(device)==0,"RollbackNotVerified")
                        rollback_accepted=True
                        print("NETWORK_ROLLBACK=accepted",flush=True)
                        require(verify_restored(device,prior_uuid) is True,"RollbackNotVerified")
                    print("NETWORK_ROLLBACK=verified",flush=True)
                except Refused:
                    if not allow_interactive_checkpoint or checkpoint_deadline is None:raise
                    # No manual cleanup or profile deletion on denial; close
                    # only owned private bus so volatile client-bound profile
                    # deactivates. NM's scoped checkpoint is the recovery
                    # authority. Wait for its deadline if still pending.
                    print("NETWORK_ROLLBACK="+("waiting_restore" if rollback_accepted else "waiting_auto"),flush=True)
                    b.close();closed=True
                    remaining=max(0,checkpoint_deadline-time.monotonic())
                    if remaining:time.sleep(remaining+1)
                    require(verify_restored(device,prior_uuid) is True,"RollbackNotVerified")
                    print("NETWORK_ROLLBACK=verified",flush=True)
                # Removal may be asynchronous immediately after the daemon
                # restores station state; require both exact owned artifacts
                # gone before reporting transfer success.
                deadline=time.monotonic()+2
                while True:
                    profile_gone=profile is None or profile_removed is None or profile_removed(profile) is True
                    if profile_gone and _runtime_profile_removed(ram_filename):break
                    if time.monotonic()>=deadline:
                        if isinstance(wired_guard,LocalFence):
                            wired_guard.journal.write("unverified",wired_guard.baseline)
                        raise Refused("ProfileCleanupUnverified")
                    time.sleep(.10)
                print("NETWORK_PROFILE_CLEANUP=verified",flush=True)
        finally:
            try:
                if agent is not None:
                    cleanup=agent.close()
                    if not cleanup:
                        # If unregister failed, the exact same private bus is
                        # still the authoritative ownership fence. Close it;
                        # the bridge must report incomplete cleanup if thread remains.
                        if not closed:b.close();closed=True
                        cleanup=agent.close()
                    require(cleanup,"ProfileSecretAgentCleanupFailed")
                    print("NETWORK_SECRET_AGENT=closed",flush=True)
            finally:
                if not closed:b.close()


class StationFence:
    """Guard for a conservative topology: a single wired NM default is required.
    Input wired is a user-confirmed NM device object, not an interface guessed
    from its name. Existing VPN/layered defaults are intentionally BLOCKED.
    Does not read SSID, peer addresses, route gateways, or DNS server strings.
    """
    def __init__(self, bus, wired, station):
        self.bus,self.wired,self.station=bus,wired,station
        p=bus.prop
        # Unmanaged TUN/TAP, WireGuard or virtual L3 egress cannot be
        # certified from NM alone. Deny rather than interrupt tunnels.
        self._links = self._physical_links()
        require(wired!=station and p(wired,DEV,"DeviceType")==1 and p(station,DEV,"DeviceType")==2)
        self.wac=p(wired,DEV,"ActiveConnection")
        require(self.wac!="/" and p(ROOT,NM,"PrimaryConnection")==self.wac)
        self.old=p(station,DEV,"ActiveConnection")
        self.old_uuid=None if self.old=="/" else p(self.old,AC,"Uuid")
        # A live VPN may be pinned to the old station without becoming default.
        for a in p(ROOT,NM,"ActiveConnections"):
            require(not p(a,AC,"Vpn"))
        self.others=set(p(ROOT,NM,"ActiveConnections"))-{self.old}
        self.w_ip4=p(wired,DEV,"Ip4Config")
        self.w_ip6=p(wired,DEV,"Ip6Config")
        require(self())
    @staticmethod
    def _physical_links():
        net=Path("/sys/class/net")
        links=set()
        for path in net.iterdir():
            if path.name=="lo": continue
            # Includes virtual tunnel, bridge and veth. Some legitimate
            # configurations consequently require a separately isolated WLAN.
            if not (path/"device").exists() and (int((path/"flags").read_text().strip(),16) & 1):
                raise Refused("unverified virtual link")
            links.add((path.name,(path/"ifindex").read_text().strip()))
        return frozenset(links)

    def __call__(self):
        p=self.bus.prop
        try:
            others=set(p(ROOT,NM,"ActiveConnections"))-{p(self.station,DEV,"ActiveConnection"),self.old}
            return (self._physical_links()==self._links and others==self.others and p(self.wired,DEV,"State")==100 and
                    p(self.wired,DEV,"ActiveConnection")==self.wac and p(self.wac,AC,"State")==2 and
                    p(self.wac,AC,"Default") and p(ROOT,NM,"PrimaryConnection")==self.wac and
                    p(self.wired,DEV,"Ip4Config")==self.w_ip4 and p(self.wired,DEV,"Ip6Config")==self.w_ip6 and
                    all(not p(a,AC,"Vpn") for a in others))
        except Exception:
            return False
    def restored(self,device,uuid0):
        if device!=self.station or uuid0!=self.old_uuid: return False
        until=time.monotonic()+8
        while time.monotonic()<until:
            p=self.bus.prop
            ac=p(device,DEV,"ActiveConnection")
            if self() and ((ac=="/" and uuid0 is None) or
                           (ac!="/" and p(ac,AC,"State")==2 and p(ac,AC,"Uuid")==uuid0)):
                return True
            time.sleep(.2)
        return False


def _valid_frequency(f):
    return type(f) is int and ((2412<=f<=2472 and (f-2412)%5==0) or f==2484 or
        (5180<=f<=5320 and (f-5180)%20==0) or (5500<=f<=5720 and (f-5500)%20==0) or
        (5745<=f<=5885 and (f-5745)%20==0))


def _unique_ap(bus,device,ssid,confirmed_bssid,frequency_mhz=None):
    require(frequency_mhz is None or _valid_frequency(frequency_mhz),"ApFrequencyMismatch")
    require(re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}",confirmed_bssid),"NetworkInputs")
    # Read only cache, compare in memory. Never print any network identifiers.
    with stage("ApCacheReadFailed"):
        aps=bus.prop(device,DEV+".Wireless","AccessPoints")
        by_bssid=[a for a in aps if bus.prop(a,NM+".AccessPoint","HwAddress").casefold()==confirmed_bssid.casefold()]
        require(len(by_bssid)<=1,"ApDuplicate")
        if not by_bssid:
            # Determine only whether an exact target SSID exists at a different
            # BSSID. No value/name is exported and no candidate is accepted here.
            same_ssid=any(bytes(bus.prop(a,NM+".AccessPoint","Ssid"))==ssid for a in aps)
            raise Refused("ApSameSsidDifferentBssid" if same_ssid else "ApNotFound")
        ap=by_bssid[0]
        require(bytes(bus.prop(ap,NM+".AccessPoint","Ssid"))==ssid,"ApSsidMismatch")
        if frequency_mhz is not None:
            require(bus.prop(ap,NM+".AccessPoint","Frequency")==frequency_mhz,"ApFrequencyMismatch")
        return ap


def _gateway_target(gateway, rows, *, authenticated_host, allow_session_gateway_candidate):
    # The offer identifies only a local transport candidate. It is not a proof
    # of endpoint identity; TLS pin observation/approval is mandatory upstream.
    require(authenticated_host is not None or allow_session_gateway_candidate is True)
    require(type(gateway) is str and len(rows)==1)
    try:
        host=ipaddress.IPv4Address(gateway)
        if authenticated_host is not None:
            require(host==ipaddress.IPv4Address(authenticated_host))
        local=ipaddress.IPv4Interface(str(rows[0]["address"])+"/"+str(rows[0]["prefix"]))
    except (ValueError,TypeError,KeyError):
        raise Refused("invalid session endpoint") from None
    net=local.network
    require(any(net.subnet_of(ipaddress.IPv4Network(block)) for block in
                ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16"))
            and 16<=net.prefixlen<=30 and host in net and
            host not in (net.network_address,net.broadcast_address,local.ip)
            and local.ip not in (net.network_address,net.broadcast_address))
    return str(host),str(local.ip)


def phy_status(iface,freq,*,_sys=Path("/sys/class/net"),_run=subprocess.run):
    """Read nl80211 static channel list; no scan/configuration or raw output."""
    try:
        require(re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}",iface) and _valid_frequency(freq))
        phy=(_sys/iface/"phy80211").resolve(strict=True).name
        require(re.fullmatch(r"phy[0-9]+",phy))
        info=_run(["iw","phy",phy,"info"],capture_output=True,text=True,check=True,timeout=2)
        matches=[line for line in info.stdout.splitlines()
                 if re.match(rf"\s*\*\s+{freq}(?:\.0+)?\s+MHz\s+\[\d+\]",line)]
        if len(matches)!=1:return "PhyUnsupported"
        if "disabled" in matches[0].lower():return "PhyDisabled"
        return "Verified"
    except Exception:return "PhyUnavailable"


def phy_supports(iface,freq,*,_sys=Path("/sys/class/net"),_run=subprocess.run):
    return phy_status(iface,freq,_sys=_sys,_run=_run)=="Verified"


def require_phy(iface,freq,checker=phy_supports):
    if checker is phy_supports:
        code=phy_status(iface,freq)
        require(code=="Verified",code if code in CODES else "PhyUnavailable")
    else:require(checker(iface,freq),"PhyUnsupported")


def checked_ap(bus,device,ssid,bssid,freq):
    # Honor's WPA2-only experiment must not negotiate 6 GHz.
    require(_valid_frequency(freq) and freq<5925,"ApFrequencyMismatch")
    ap=_unique_ap(bus,device,ssid,bssid,freq)
    # NM_802_11_AP_SEC_KEY_MGMT_PSK=0x100. Require RSN PSK support.
    with stage("ApCacheReadFailed"):
        require(bus.prop(ap,NM+".AccessPoint","RsnFlags") & 0x100,"ApRsnPskMissing")
    return ap


def find_ap(bus,device,ssid,bssid,freq,*, allow_active_scan=False,allow_unspecified_frequency=False,
            topology_guard, _clock=time.monotonic, _sleep=time.sleep,
            _phy=phy_supports):
    unspecified=type(freq) is int and freq==0 and allow_unspecified_frequency is True
    require(type(ssid) is bytes and 1<=len(ssid)<=32 and
            (unspecified or (_valid_frequency(freq) and freq<5925)),"NetworkInputs")
    with stage("TopologyChanged"):require(topology_guard() is True,"TopologyChanged")
    with stage("PhyUnavailable"):iface=bus.prop(device,DEV,"Interface")
    if not unspecified:require_phy(iface,freq,_phy)
    def verified_candidate():
        if not unspecified:return checked_ap(bus,device,ssid,bssid,freq)
        # AOSP configuration default 0 means no requested frequency. Do not
        # guess channels: exactly one matching SSID+BSSID on selected adapter
        # supplies its actual frequency, then enforce supported/RSN WPA2.
        ap=_unique_ap(bus,device,ssid,bssid)
        actual=bus.prop(ap,NM+".AccessPoint","Frequency")
        require(_valid_frequency(actual),"ApFrequencyMismatch")
        require_phy(iface,actual,_phy)
        return checked_ap(bus,device,ssid,bssid,actual)
    try:
        return verified_candidate()
    except Refused as e:
        # Only genuine target absence may trigger the one directed scan. A
        # matching BSSID with invalid fields/RSN is an unsafe conflict, not
        # an excuse to scan/retry or relax identity.
        if e.code not in ("ApNotFound","ApSameSsidDifferentBssid"):raise
        require(allow_active_scan is True,"ScanNotAuthorized")
        with stage("TopologyChanged"):require(topology_guard() is True,"TopologyChanged")
    with stage("ApCacheReadFailed"):
        old=bus.prop(device,DEV+".Wireless","LastScan")
    end=_clock()+7
    with stage("ScanRequestFailed"):
        bus.call(device,DEV+".Wireless","RequestScan",
                 bus.G.Variant("(a{sv})",({"ssids":bus.G.Variant("aay",[ssid])},)))
    print("NETWORK_DIRECTED_SCAN=requested",flush=True)
    while _clock()<end:
        with stage("TopologyChanged"):require(topology_guard() is True,"TopologyChanged")
        with stage("ApCacheReadFailed"):
            advanced=bus.prop(device,DEV+".Wireless","LastScan")>old
        if advanced:
            print("NETWORK_DIRECTED_SCAN=completed",flush=True)
            try:return verified_candidate()
            except Refused as e:
                if e.code=="ApNotFound":raise Refused("ApNotFoundAfterScan") from None
                raise
        _sleep(.15)
    raise Refused("ScanTimeout")


OUI=b'\x50\x6f\x9a\x09'


def go_identity(ies,peer,ssid):
    try:
        require(type(ies) is bytes and len(ies)<=8192 and type(peer) is bytes and len(peer)==6
                and type(ssid) is bytes and 1<=len(ssid)<=32)
        # Complete IE TLVs. Concatenate P2P vendor-specific IE payloads as
        # attributes may span multiple P2P IEs.
        off=0; fragments=[]
        while off<len(ies):
            require(off+2<=len(ies))
            kind,size=ies[off:off+2];off+=2
            require(off+size<=len(ies))
            item=ies[off:off+size];off+=size
            if kind==221 and item.startswith(OUI):fragments.append(item[4:])
        if not fragments:return "Unavailable"
        blob=b''.join(fragments);off=0;attrs={}
        while off<len(blob):
            require(off+3<=len(blob))
            kind=blob[off];size=int.from_bytes(blob[off+1:off+3],'little');off+=3
            require(off+size<=len(blob) and kind not in attrs)
            attrs[kind]=blob[off:off+size];off+=size
        cap=attrs.get(2,b'')
        require(len(cap)==2 and bool(cap[1]&1)) # P2P Group Owner bit
        evidence=[]
        if 3 in attrs: # P2P Device ID
            require(len(attrs[3])==6);evidence.append(attrs[3])
        if 13 in attrs: # P2P Device Info; address + methods + primary type + count
            require(len(attrs[13])>=17);evidence.append(attrs[13][:6])
        if 15 in attrs: # P2P Group ID = GO Device Address followed by exact SSID
            require(len(attrs[15])==6+len(ssid) and attrs[15][6:]==ssid)
            evidence.append(attrs[15][:6])
        if not evidence:return "Unavailable"
        return "Match" if all(x==peer for x in evidence) else "Conflict"
    except Exception:return "Conflict"


def matches_go(ies,peer,ssid):
    return go_identity(ies,peer,ssid)=="Match"


def supplicant_go_identity(bus,iface,nm_candidate_bssid,ssid,peer,frequency):
    """Only inspect BSS already cached by same selected supplicant interface.
    bus is PrivateBus; use same private Gio connection but addressed to
    supplicant's verified unique owner. No scan/activation. Returns fixed category."""
    try:
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",iface))
        require(re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}",nm_candidate_bssid))
        require(re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}",peer))
        mac=bytes.fromhex(nm_candidate_bssid.replace(':',''))
        device=bytes.fromhex(peer.replace(':',''))
        G=bus.G;gio=bus.gio
        svc="fi.w1.wpa_supplicant1"
        def call(owner,path,inter,method,params):
            return bus.b.call_sync(owner,path,inter,method,params,None,
                    gio.DBusCallFlags.NO_AUTO_START,1500,None).unpack()
        owner,=call("org.freedesktop.DBus","/org/freedesktop/DBus",
                     "org.freedesktop.DBus","GetNameOwner",G.Variant("(s)",(svc,)))
        path,=call(owner,"/fi/w1/wpa_supplicant1",svc,"GetInterface",G.Variant("(s)",(iface,)))
        def prop(p,i,k):
            return call(owner,p,"org.freedesktop.DBus.Properties","Get",G.Variant("(ss)",(i,k)))[0]
        require(prop(path,svc+".Interface","Ifname")==iface)
        bsses=prop(path,svc+".Interface","BSSs")
        require(len(bsses)<=256)
        matches=[]
        for bss in bsses:
            if bytes(prop(bss,svc+".BSS","BSSID"))==mac:
                if bytes(prop(bss,svc+".BSS","SSID"))==ssid:
                    age=prop(bss,svc+".BSS","Age")
                    freq=prop(bss,svc+".BSS","Frequency")
                    if type(age) is not int or not 0<=age<=5 or freq!=frequency:
                        return "Unavailable"
                    matches.append(bytes(prop(bss,svc+".BSS","IEs")))
        if len(matches)>1:return "Conflict"
        if not matches:return "Unavailable"
        return go_identity(matches[0],device,ssid)
    except Exception:return "Unavailable"


class ApBinding:
    __slots__=("path","bssid","frequency","method")
    def __init__(self,path,bssid,frequency,method):
        self.path,self.bssid,self.frequency,self.method=path,bssid,frequency,method


def _safe_bssid(mac):
    if not isinstance(mac,str) or not re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}",mac):
        return False
    b=bytes.fromhex(mac.replace(":",""))
    return b not in (bytes(6),b"\x02"+bytes(5)) and not (b[0]&1)


def _ap_fresh(bus,ap,boot,scan_started=None):
    # NM AccessPoint.LastSeen: monotonic CLOCK_BOOTTIME seconds. For the
    # optional weaker candidate require evidence from this completed scan,
    # not just an old cache; round start down only to the API's second bucket.
    with stage("ApCacheReadFailed"):
        seen=bus.prop(ap,NM+".AccessPoint","LastSeen")
    now=boot()
    if type(seen) is not int or seen<0 or seen>int(now) or now-seen>5:return False
    if scan_started is not None and seen<int(scan_started):return False
    return True


def find_honor_binding(bus,device,ssid,peer,freq,*,allow_active_scan=False,
                       allow_unspecified_frequency=False,allow_ssid_psk_candidate=False,
                       topology_guard,_clock=time.monotonic,
                       _boot=lambda:time.clock_gettime(time.CLOCK_BOOTTIME),_sleep=time.sleep,
                       _phy=phy_supports,_p2p_identity=supplicant_go_identity):
    """Exact BSSID OR public P2P GO identity proof, then separately approved
    one-shot scoped PSK candidate only when mapping evidence is unavailable.
    A candidate is not an authenticated device: exact BSSID association with
    temporary PSK and independent explicit TLS pin are still mandatory.
    No same-name multi-candidate selection or fallback on conflict."""
    unspecified=type(freq) is int and freq==0 and allow_unspecified_frequency is True
    require(type(ssid) is bytes and 1<=len(ssid)<=32 and _safe_bssid(peer) and
            (unspecified or _valid_frequency(freq)),"NetworkInputs")
    with stage("TopologyChanged"):require(topology_guard() is True,"TopologyChanged")
    with stage("PhyUnavailable"):iface=bus.prop(device,DEV,"Interface")
    if not unspecified:require_phy(iface,freq,_phy)
    def candidate(scan_started=None):
        with stage("ApCacheReadFailed"):
            aps=bus.prop(device,DEV+".Wireless","AccessPoints")
            require(len(aps)<=512,"ApCacheReadFailed")
            exact_addr=[];exact_ssid=[]
            for ap in aps:
                bssid=bus.prop(ap,NM+".AccessPoint","HwAddress")
                if bssid.casefold()==peer.casefold():
                    exact_addr.append(ap)
                # Compare only exact authenticated target, do not retain names.
                if bytes(bus.prop(ap,NM+".AccessPoint","Ssid"))==ssid:
                    exact_ssid.append(ap)
            require(len(exact_addr)<=1,"ApDuplicate")
            if exact_addr and exact_addr[0] not in exact_ssid:
                raise Refused("ApSsidMismatch")
            # Even a known MAC cannot authorize selecting among multiple
            # target-name candidates when resolving an address mismatch.
            require(len(exact_ssid)<=1,"ApDuplicateSsid")
            require(bool(exact_ssid),"ApNotFound")
            ap=exact_ssid[0]
            bssid=bus.prop(ap,NM+".AccessPoint","HwAddress")
            require(_safe_bssid(bssid),"ApBssidInvalid")
            actual=bus.prop(ap,NM+".AccessPoint","Frequency")
            require(_valid_frequency(actual) and (unspecified or actual==freq),"ApFrequencyMismatch")
            require_phy(iface,actual,_phy)
            require(bus.prop(ap,NM+".AccessPoint","RsnFlags") & 0x100,"ApRsnPskMissing")
        require(_ap_fresh(bus,ap,_boot,scan_started),"ApStale")
        if bssid.casefold()==peer.casefold():
            return ApBinding(ap,bssid,actual,"ExactBssid")
        evidence=_p2p_identity(bus,iface,bssid,ssid,peer,actual)
        if evidence=="Conflict":raise Refused("ApP2pIdentityConflict")
        if evidence=="Match":return ApBinding(ap,bssid,actual,"P2pGoIdentity")
        require(evidence=="Unavailable","ApDeviceIdentityUnverified")
        # A cached SSID alone is never a fallback. It must have a timestamp
        # from this completed explicit directed scan and user's additional
        # local risk approval; then one actual BSSID and one WPA2 PSK attempt.
        if allow_ssid_psk_candidate is True and scan_started is not None:
            return ApBinding(ap,bssid,actual,"SessionPskCandidate")
        raise Refused("ApDeviceIdentityUnverified")
    try:
        return candidate()
    except Refused as e:
        # Only stale/absent/unproven mapping may lead to one directed scan.
        # Any explicit conflicting identity/invalid RSN/frequency stops.
        if e.code not in ("ApStale","ApNotFound","ApDeviceIdentityUnverified"):raise
        require(allow_active_scan is True,"ScanNotAuthorized")
        with stage("TopologyChanged"):require(topology_guard() is True,"TopologyChanged")
    with stage("ApCacheReadFailed"):
        old=bus.prop(device,DEV+".Wireless","LastScan")
    scan_started=_boot()
    end=_clock()+7
    with stage("ScanRequestFailed"):
        bus.call(device,DEV+".Wireless","RequestScan",
                 bus.G.Variant("(a{sv})",({"ssids":bus.G.Variant("aay",[ssid])},)))
    print("NETWORK_DIRECTED_SCAN=requested",flush=True)
    while _clock()<end:
        with stage("TopologyChanged"):require(topology_guard() is True,"TopologyChanged")
        with stage("ApCacheReadFailed"):
            advanced=bus.prop(device,DEV+".Wireless","LastScan")>old
        if advanced:
            print("NETWORK_DIRECTED_SCAN=completed",flush=True)
            try:return candidate(scan_started)
            except Refused as e:
                if e.code=="ApNotFound":raise Refused("ApNotFoundAfterScan") from None
                raise
        _sleep(.15)
    raise Refused("ScanTimeout")


TABLE=31901
PRIORITY=30000


def _ip(*args):
    try:
        p=subprocess.run(["ip","-N","-j","-4",*args],capture_output=True,text=True,
                         check=True,timeout=2)
        require(len(p.stdout)<=1024*1024)
        data=json.loads(p.stdout)
        require(type(data) is list and all(type(x) is dict for x in data))
        return data
    except Exception:
        raise Refused("RouteLookupUnavailable") from None


def _table(x):
    return str(x.get("table","main"))


def _canonical(rows):
    return sorted(json.dumps(row,sort_keys=True) for row in rows)


class RouteFence:
    def __init__(self,iface,*,_query=_ip):
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",iface) and iface!="lo")
        self.iface,self.q=iface,_query
        self.before=self.q("rule","show")
        require(all(x.get("priority")!=PRIORITY and _table(x)!=str(TABLE) for x in self.before),"RoutePriorityConflict")
        require(not self.table_routes(),"RouteTableBusy")
        self.before_rules=_canonical(self.before)

    def table_routes(self):
        return [x for x in self.q("route","show","table","all") if _table(x)==str(TABLE)]

    def profile_rule(self,V):
        return V("aa{sv}",[{"family":V("i",2),"priority":V("u",PRIORITY),
                            "oifname":V("s",self.iface),"table":V("u",TABLE)}])

    def active(self,host,source):
        """Call after DHCP and before/after every connect. Fail closed on route
        mismatch, additional rules, default or indirect routes."""
        self.last_error=None
        try:
            rows=self.q("rule","show")
            ours=[x for x in rows if x.get("priority")==PRIORITY]
            require(len(ours)==1 and ours[0].get("oif")==self.iface and
                    _table(ours[0])==str(TABLE),"RouteRuleMissing")
            # Exact neutral source/destination and no additional/inverted
            # selectors. Optional protocol metadata is not a selector.
            rule=ours[0]
            require(set(rule).issubset({"priority","oif","table","src","dst","protocol","action"})
                    and rule.get("src","all") in ("all","0.0.0.0/0")
                    and rule.get("dst","all") in ("all","0.0.0.0/0")
                    and rule.get("action","to_tbl") in ("to_tbl","lookup"),"RouteRuleSelectorMismatch")
            require(_canonical([x for x in rows if x.get("priority")!=PRIORITY])==self.before_rules,"RouteForeignChange")
            table=self.table_routes()
            require(table and all(x.get("dev")==self.iface and x.get("dst") not in (None,"default","0.0.0.0/0")
                                and "gateway" not in x and "nexthops" not in x for x in table),"RouteTableUnsafe")
            out=self.q("route","get",host,"from",source,"oif",self.iface)
            require(len(out)==1 and out[0].get("dev")==self.iface and
                    _table(out[0])==str(TABLE) and out[0].get("dst")==host and
                    out[0].get("from")==source and "gateway" not in out[0] and
                    "nexthops" not in out[0] and out[0].get("type","unicast")=="unicast","RouteLookupMismatch")
            return True
        except Refused as e:
            self.last_error=e.code
            return False
        except Exception:
            self.last_error="RouteLookupUnavailable"
            return False

    def restored(self):
        try:return _canonical(self.q("rule","show"))==self.before_rules and not self.table_routes()
        except Exception:return False


@contextmanager
def station_streams(*, armed=False, allow_wifi_interruption=False, device, wired,
                    ssid, psk, authenticated_bssid, authenticated_host=None, port,
                    allow_session_gateway_candidate=False, local_journal=None,frequency_mhz=None,allow_directed_scan=False,allow_scoped_route=False,allow_unspecified_frequency=False,allow_ssid_psk_candidate=False,allow_private_secret_agent=False,local_mac=None):
    """Return connect() factory for up to three streams to exactly one endpoint.
    Requires independently verified/confirmed AP BSSID. Strictly compares gateway
    with authenticated host unless caller separately permits an unverified candidate.
    connect.endpoint is a numeric (host, port) tuple, not an identity guarantee.
    Socket FDs remain noninheritable; POSIX subprocess may use pass_fds.
    """
    require(armed is True and allow_wifi_interruption is True and type(port) is int and 0<port<65536)
    require(authenticated_host is not None or allow_session_gateway_candidate is True)
    require(allow_private_secret_agent is True,"ProfileSecretAgentApprovalRequired")
    require(_safe_bssid(local_mac),"LocalMacMismatch")
    _runtime_profile_directory()
    require(frequency_mhz is None or _valid_frequency(frequency_mhz) or
            (type(frequency_mhz) is int and frequency_mhz==0 and allow_unspecified_frequency is True))
    with stage("NetworkServiceUnavailable"):read=PrivateBus()
    try:
        with stage("TopologySnapshot"):
            fence=LocalFence(read,device,local_journal) if local_journal is not None else StationFence(read,wired,device)
        # No direct ip rule/route mutation. The exclusive table/rule must be
        # unused before any scan or activation and only the profile owns it.
        with stage("RoutePreflight"):
            route_fence=RouteFence(read.prop(device,DEV,"Interface")) if allow_scoped_route is True else None
            if frequency_mhz is not None:require(route_fence is not None,"RoutePreflight")
        try:
            if frequency_mhz is not None:
                binding=find_honor_binding(read,device,ssid,authenticated_bssid,frequency_mhz,
                           allow_active_scan=allow_directed_scan,
                           allow_unspecified_frequency=allow_unspecified_frequency,
                           allow_ssid_psk_candidate=allow_ssid_psk_candidate,
                           topology_guard=lambda:fence() and read.prop(device,DEV,"ActiveConnection")==fence.old)
                ap=binding.path
                # Lock the actual verified/candidate BSSID and frequency
                # before activation. Never use the offered device MAC as
                # a guess if it has been shown to designate a different role.
                authenticated_bssid=binding.bssid
                frequency_mhz=binding.frequency
                print("NETWORK_AP_BINDING="+binding.method,flush=True)
                with stage("ApFrequencyLockFailed"):
                    require(_valid_frequency(frequency_mhz) and
                            checked_ap(read,device,ssid,authenticated_bssid,frequency_mhz)==ap and
                            phy_supports(read.prop(device,DEV,"Interface"),frequency_mhz),"ApFrequencyLockFailed")
            else:
                ap=_unique_ap(read,device,ssid,authenticated_bssid,frequency_mhz)
        except Exception:
            if local_journal is not None:
                try:
                    if not read.prop(ROOT,NM,"Checkpoints") and _local_snapshot(read)==fence.baseline:
                        local_journal.write("not_modified",fence.baseline)
                except Exception:pass
            raise
        print("NETWORK_AP_MATCH=verified",flush=True)
        def restored(dev,prior_uuid):
            # Checkpoint must have ended, not just a coincidentally equal
            # configuration while timed rollback remains outstanding.
            try:
                if read.prop(ROOT,NM,"Checkpoints"):return False
            except Exception:return False
            verified=fence.restored(dev,prior_uuid)
            route_ok=route_fence is None or route_fence.restored()
            if not route_ok and local_journal is not None:
                local_journal.write("unverified",fence.baseline)
            return verified and route_ok
        def profile_removed(path):
            # Check only membership of the owner-created path, not other
            # profile contents or any secret. Do not remove others' profiles.
            try:
                return path not in read.prop(ROOT+"/Settings",NM+".Settings","Connections")
            except Exception:return False
        with temporary_station(armed=armed,allow_wifi_interruption=allow_wifi_interruption,
                device=device,ssid=ssid,psk=psk,ap_path=ap,wired_guard=fence,
                verify_restored=restored,expected_bssid=authenticated_bssid,frequency_mhz=frequency_mhz,
                route_fence=route_fence,allow_interactive_checkpoint=local_journal is not None,
                profile_removed=profile_removed,allow_private_secret_agent=allow_private_secret_agent,local_mac=local_mac) as (b,active,dev,authorized):
            psk=None  # release Python string reference; immutable copies cannot be guaranteed zeroized
            # scoped checkpoint is 90s; don't issue new sockets in its last 20s.
            end=min(time.monotonic()+50,authorized.deadline-7)
            held=[]
            live=True
            def capture():
                authorized()
                require(live and time.monotonic()<end,"LeaseExpired")
                p=b.prop
                require((checked_ap(b,dev,ssid,authenticated_bssid,frequency_mhz) if frequency_mhz is not None
                    else _unique_ap(b,dev,ssid,authenticated_bssid))==ap)
                conf=p(dev,DEV,"Ip4Config")
                require(conf!="/" and p(active,AC,"Ip4Config")==conf
                        and p(dev,DEV,"Dhcp4Config")!="/","DhcpConfigurationMissing")
                gateway=p(conf,NM+".IP4Config","Gateway")
                # never-default may suppress the installed gateway. The
                # isolated DHCP offer may still expose exactly one router.
                dhcp=p(dev,DEV,"Dhcp4Config")
                offer=p(dhcp,NM+".DHCP4Config","Options")
                routers=offer.get("routers")
                require(type(routers) is str and len(routers.split())==1,"DhcpRouterMissing")
                offered=routers.split()[0]
                require(not gateway or gateway==offered,"DhcpRouterConflict")
                gateway=offered
                rows=p(conf,NM+".IP4Config","AddressData")
                with stage("GatewayCandidateInvalid"):
                    host,local=_gateway_target(gateway,rows,authenticated_host=authenticated_host,
                            allow_session_gateway_candidate=allow_session_gateway_candidate)
                name=p(dev,DEV,"IpInterface")
                require(re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}",name) and name!="lo")
                if route_fence is not None:
                    require(name==route_fence.iface,"RouteFenceFailed")
                    require(route_fence.active(host,local),route_fence.last_error or "RouteFenceFailed")
                return (name,socket.if_nametoindex(name)),local,host
            with stage("ProfileLeaseMismatch"):
                link,local,host=capture()
            # The initial candidate PHY and resulting actual interface are
            # checked once each; periodic lease checks keep AP frequency and
            # ifindex stable without repeatedly spawning iw.
            if frequency_mhz is not None:
                require(phy_supports(link[0],frequency_mhz))
            def connect():
                require(len(held)<3 and capture()==(link,local,host))
                with stage("SocketConnectFailed"):
                    s=_connect(link,local,str(host),port)
                try:
                    require(capture()==(link,local,host))
                    held.append(s)
                    return s
                except BaseException:
                    s.close()
                    raise
            try:
                def guard():
                    connect.last_error=None
                    try:
                        if capture()==(link,local,host):return True
                        connect.last_error="ProfileLeaseMismatch"
                    except Refused as e:connect.last_error=e.code
                    except Exception:connect.last_error="NetworkUnknown"
                    return False
                connect.guard=guard
                connect.last_error=None
                connect.endpoint=(host,port)
                connect.gateway_candidate=authenticated_host is None
                yield connect
            finally:
                live=False
                for s in held:s.close()
    finally:
        read.close()


def _local_snapshot(bus):
    """Digest only; actual routes/addresses/DNS stay in process memory.
    Never print records or change global routes/VPN configurations."""
    import hashlib,json,subprocess
    p=bus.prop
    active=[]
    for a in p(ROOT,NM,"ActiveConnections"):
        activity=(str(p(a,AC,"Uuid")),bool(p(a,AC,"Vpn")),
                  sorted(str(d) for d in p(a,AC,"Devices")),
                  bool(p(a,AC,"Default")),bool(p(a,AC,"Default6")))
        dns=[]
        for key,iface in (("Ip4Config",NM+".IP4Config"),("Ip6Config",NM+".IP6Config")):
            conf=p(a,AC,key)
            if conf!="/":
                # NM 1.54.3 exposes IPv4 NameserverData (a{sv} rows), but
                # IPv6 IP6Config uses Nameservers (aay), each address 16
                # octets. Use the documented equivalent IPv6 property
                # directly; an unexpected read or malformed value fails closed.
                if key=="Ip6Config":
                    values=p(conf,iface,"Nameservers")
                    require(isinstance(values,(list,tuple)))
                    canonical=[]
                    for entry in values:
                        require(isinstance(entry,(list,tuple,bytes,bytearray)) and len(entry)==16)
                        require(all(type(v) is int and 0<=v<=255 for v in entry))
                        canonical.append(bytes(entry).hex())
                    dns.append((key,canonical))
                else:
                    dns.append((key,str(p(conf,iface,"NameserverData"))))
        active.append((activity,dns))
    def stable(items):
        # Ignore countdowns/counters only, not actual table, interface,
        # metrics, gateway, rule order, route flags or source addresses.
        return sorted((json.dumps({k:v for k,v in x.items()
                       if k not in ("expires","cache","used","lastuse")},
                       sort_keys=True,separators=(",",":")) for x in items))
    data=[sorted(active)]
    for cmd in (["ip","-j","route","show","table","all"],["ip","-j","-6","route","show","table","all"],
                ["ip","-j","rule","show"],["ip","-j","-6","rule","show"]):
        out=subprocess.run(cmd,check=True,capture_output=True,timeout=3).stdout
        require(len(out)<=1024*1024)
        data.append(stable(json.loads(out)))
    # Include actual effective DNS file even for non-NM resolver settings.
    data.append(Path("/etc/resolv.conf").read_bytes().hex())
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(",",":")).encode()).hexdigest()


class LocalRecoveryJournal:
    """Private persistent status only: no IP, names, VPN secrets or credentials.
    Atomic replacement. A killed process leaves the pending record and the
    server-owned NM 90s checkpoint is the recovery authority, not this file."""
    def __init__(self, directory):
        import os
        self.dir=Path(directory)
        st=self.dir.stat()
        require(self.dir.is_dir() and st.st_uid==os.geteuid() and st.st_mode&0o777==0o700)
        self.path=self.dir/"rollback-status.json"
    def write(self,state,before=None):
        import json,os,tempfile
        require(state in ("pending","restored","unverified","not_modified"))
        obj={"state":state,"baseline_sha256":before,"checked_utc":int(time.time())}
        fd,tmp=tempfile.mkstemp(prefix=".rollback-",dir=self.dir)
        try:
            with os.fdopen(fd,"w") as f:
                json.dump(obj,f,separators=(",",":"));f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
            d=os.open(self.dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(d)
            finally:os.close(d)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    def read(self):
        import json,os
        fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd);require(st.st_uid==os.geteuid() and st.st_mode&0o777==0o600 and st.st_size<=1024)
            obj=json.loads(os.read(fd,1024))
        finally:os.close(fd)
        require(re.fullmatch(r"[0-9a-f]{64}",obj.get("baseline_sha256") or ""))
        return obj


class LocalFence:
    """Explicit local-owner station-only transaction, no control-link promise.
    Allows existing VPN/virtual links, never reconfigures them. User accepts
    possible temporary connectivity interruption. Verify exact post-rollback
    baseline digest; if missing evidence, no success claim or retry."""
    def __init__(self,bus,station,journal):
        self.bus,self.station,self.journal=bus,station,journal
        self.pending=None
        p=bus.prop
        require(p(station,DEV,"DeviceType")==2 and p(station,DEV,"State") in (30,100))
        self.old=p(station,DEV,"ActiveConnection")
        self.old_uuid=None if self.old=="/" else p(self.old,AC,"Uuid")
        self.baseline=_local_snapshot(bus)
        self.other_uuids={str(p(a,AC,"Uuid")) for a in p(ROOT,NM,"ActiveConnections") if a!=self.old}
        require(not p(ROOT,NM,"Checkpoints"))
        # Must be durable before the private NM transaction is attempted.
        journal.write("pending",self.baseline)
    def __call__(self):
        try:
            p=self.bus.prop
            own=p(self.station,DEV,"ActiveConnection")
            others=set()
            for ac in p(ROOT,NM,"ActiveConnections"):
                if ac in (own,self.old):continue
                ident=str(p(ac,AC,"Uuid"))
                if self.pending is not None and (ident,ac)==(self.pending[0],self.pending[2]) and                         p(ac,AC,"Connection")==self.pending[1] and p(ac,AC,"Devices") in ([],[self.station]):continue
                others.add(ident)
            # Existing VPN may temporarily cease operating; no new foreign
            # active profile may appear during our scoped experiment.
            return p(self.station,DEV,"DeviceType")==2 and others.issubset(self.other_uuids)
        except Exception:return False
    def restored(self,device,uuid0):
        if device!=self.station or uuid0!=self.old_uuid:
            self.journal.write("unverified",self.baseline);return False
        until=time.monotonic()+15
        while time.monotonic()<until:
            try:
                p=self.bus.prop;ac=p(device,DEV,"ActiveConnection")
                old_ok=(ac=="/" and uuid0 is None) or (ac!="/" and
                    p(ac,AC,"State")==2 and p(ac,AC,"Uuid")==uuid0)
                if old_ok and _local_snapshot(self.bus)==self.baseline:
                    self.journal.write("restored",self.baseline);return True
            except Exception:pass
            time.sleep(.3)
        self.journal.write("unverified",self.baseline);return False
