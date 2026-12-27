#!/usr/bin/python3
"""One explicitly armed, local owner-only native receive trial.

Dry run is default. Caller must first establish an authenticated system Bluetooth
pairing with the owner's phone, a separate real wired control link (no concurrent
tunnels/bridge/default conflicts), and authorize temporary Wi-Fi interruption,
local MAC disclosure, bounded in-memory decode and the one DHCP candidate.
No arbitrary file reads, no installation, no persisted credentials; output is a
new private temporary directory containing only the pre-known test fixture.
"""
import argparse
import array
import importlib.util
import ipaddress
import os
from pathlib import Path
import re
import resource
import select
import signal
import socket
import struct
import sys
import subprocess
import tempfile
import time

def load_network():
    path=Path(__file__).resolve().parents[1]/"docs/ns-review/owned_p2p.py"
    spec=importlib.util.spec_from_file_location("owned_p2p",path)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module

def stop_child(child):
    if child is None or child.poll() is not None:
        return
    child.terminate()
    try: child.wait(timeout=4)
    except subprocess.TimeoutExpired: child.kill();child.wait(timeout=2)

def disclosed_mac_frame(buf,n):
    if n!=10 or buf[:4]!=b"MAC1":raise ValueError()
    raw=bytes(buf[4:10])
    if not any(raw) or raw[0]&1 or raw==b"\x02\x00\x00\x00\x00\x00":raise ValueError()
    return ":".join(f"{x:02X}" for x in raw)


def parameter_frame(buf,n,allow_honor=False):
    # Private exact one-shot IPC; never log values. Honor P2P2 explicitly
    # includes a numeric frequency. Reference P2P1 remains unchanged.
    if not 25<=n<=128 or buf[:4] not in (b"P2P1",b"P2P2"):
        raise ValueError()
    honor=buf[:4]==b"P2P2"
    if honor and not allow_honor:raise ValueError()
    ns,np,port=struct.unpack(">BBH",buf[4:8])
    offset=12 if honor else 8
    freq=struct.unpack(">I",buf[8:12])[0] if honor else None
    if honor and freq!=0 and not ((2412<=freq<=2472 and (freq-2412)%5==0) or freq==2484 or
                      (5180<=freq<=5320 and (freq-5180)%20==0) or (5500<=freq<=5720 and (freq-5500)%20==0) or
                      (5745<=freq<=5885 and (freq-5745)%20==0)):
        raise ValueError()
    if not (8<=ns<=32 and 8<=np<=64 and 0<port<65536 and n==offset+17+ns+np):
        raise ValueError()
    mac=buf[offset:offset+17].decode("ascii")
    ssid=bytes(buf[offset+17:offset+17+ns])
    psk=buf[offset+17+ns:n].decode("ascii")
    if not ssid.startswith(b"DIRECT-") or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}",mac):
        raise ValueError()
    if not psk.isascii() or not all(32<=ord(c)<=126 for c in psk) or (len(psk)==64 and not re.fullmatch(r"[0-9a-fA-F]{64}",psk)):
        raise ValueError()
    return ssid,psk,mac,port,freq

def handoff_socket(ctl,connect):
    if not ctl.recv(8)==b"C":
        raise ValueError()
    # Python timeout-mode sockets share O_NONBLOCK across SCM_RIGHTS.
    # The receiver uses blocking TLS with its own per-operation deadlines.
    # Only the receiver keeps the connection after a successful handoff.
    with connect() as stream:
        host,port=connect.endpoint
        frame=b"F"+ipaddress.IPv4Address(host).packed+struct.pack(">H",port)
        stream.setblocking(True)
        if ctl.sendmsg([frame],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array("i",[stream.fileno()]))])!=len(frame):
            raise ValueError()

def broker(ctl,child,connect,refused=None):
    # Subprocess cannot create its own network sockets. Parent authorizes each
    # of exactly three fd requests on one scoped connection and continuously
    # checks ownership; hard timeout also bounds waiting for human pin approval.
    until=time.monotonic()+46
    sent=0
    while child.poll() is None:
        if time.monotonic()>=until:
            if refused:raise refused("LeaseExpired")
            raise ValueError()
        if not connect.guard():
            if refused:raise refused(getattr(connect,"last_error",None) or "ProfileLeaseMismatch")
            raise ValueError()
        if select.select([ctl],[],[],.25)[0]:
            if sent>=3:
                if refused:raise refused("SocketHandoffFailed")
                raise ValueError()
            handoff_socket(ctl,connect)
            sent+=1
    if child.returncode!=0 or sent!=3:
        if refused:raise refused("ReceiverProcessFailed")
        raise ValueError()

def owner_local_terminal():
    # This is an interactive local UX gate, not a proof that same-UID code
    # cannot emulate a tty. The remote assistant must never run this mode.
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    if any(os.environ.get(k) for k in ("SSH_CONNECTION","SSH_CLIENT","SSH_TTY")):
        return False
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    try:
        sessions=subprocess.run(["loginctl","list-sessions","--no-legend","--no-pager"],check=True,capture_output=True,text=True,timeout=3).stdout
        for line in sessions.splitlines():
            parts=line.split()
            if len(parts)<2 or parts[1]!=str(os.getuid()):continue
            result=subprocess.run(["loginctl","show-session",parts[0],"-p","Active","-p","Remote","-p","Seat","-p","Type"],check=True,capture_output=True,text=True,timeout=3).stdout
            props=dict(x.split("=",1) for x in result.splitlines() if "=" in x)
            if props.get("Active")=="yes" and props.get("Remote")=="no" and props.get("Seat")=="seat0" and props.get("Type") in ("wayland","x11"):
                return True
    except Exception:return False
    return False

def local_journal(net):
    state=Path(os.environ.get("XDG_STATE_HOME",str(Path.home()/".local/state")))
    state.mkdir(parents=True,exist_ok=True,mode=0o700)
    # A dedicated per-run private status directory. This is created only after
    # the owner personally approves the local experiment in a real terminal.
    journal=net.LocalRecoveryJournal(tempfile.mkdtemp(prefix="ns01-local-rollback-",dir=state))
    print("ROLLBACK_STATUS="+str(journal.path),flush=True)
    return journal

def verify_local(net,path):
    journal=net.LocalRecoveryJournal(Path(path).parent)
    if Path(path)!=journal.path:raise ValueError()
    evidence=journal.read()
    bus=net.PrivateBus()
    try:ok=not bus.prop(net.ROOT,net.NM,"Checkpoints") and net._local_snapshot(bus)==evidence["baseline_sha256"]
    finally:bus.close()
    # A later snapshot cannot certify independent watchdog cleanup.
    verified=ok and evidence["state"]=="restored"
    print("CURRENT_NETWORK_BASELINE="+("matches" if ok else "unverified"),flush=True)
    print("LOCAL_ROLLBACK_VERIFIED="+str(verified).lower(),flush=True)
    return 0 if verified else 2

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true")
    p.add_argument("--run-local",action="store_true")
    p.add_argument("--review-schema-on-reject",action="store_true")
    p.add_argument("--honor-ble-protected",action="store_true")
    p.add_argument("--allow-ssid-psk-candidate",action="store_true")
    p.add_argument("--allow-private-secret-agent",action="store_true")
    p.add_argument("--allow-private-p2p-helper",action="store_true")
    p.add_argument("--verify-local-rollback")
    p.add_argument("--preflight",action="store_true")
    p.add_argument("--preflight-local",action="store_true")
    for flag in ("confirm-owner-device","allow-local-wifi-mac-disclosure",
                 "allow-authenticated-p2p-decode","allow-wifi-interruption",
                 "allow-session-gateway-candidate","approve-known-test-file"):
        p.add_argument("--"+flag,action="store_true")
    p.add_argument("--station-device")
    p.add_argument("--wired-device")
    p.add_argument("--decoder")
    p.add_argument("--receiver")
    p.add_argument("--fixture-name")
    p.add_argument("--fixture-size",type=int)
    p.add_argument("--fixture-sha256")
    a=p.parse_args()
    if a.verify_local_rollback:
        if a.run or a.run_local or a.preflight or a.preflight_local:p.error("separate rollback verification only")
        return verify_local(load_network(),a.verify_local_rollback)
    if a.preflight_local:
        if a.run or a.run_local or a.preflight or not a.station_device:p.error("separate read-only local topology check")
        net=load_network();read=net.PrivateBus()
        try:
            net.require(read.prop(a.station_device,net.DEV,"DeviceType")==2 and
                        read.prop(a.station_device,net.DEV,"State") in (30,100) and
                        not read.prop(net.ROOT,net.NM,"Checkpoints"))
            net._local_snapshot(read)
            if a.allow_private_secret_agent:net._runtime_profile_directory()
            if a.honor_ble_protected:
                iface=read.prop(a.station_device,net.DEV,"Interface")
                net.RouteFence(iface)
                net.require(any(net.phy_supports(iface,f) for f in (2412,2437,2462,5180,5745)))
            print("LOCAL_TOPOLOGY_PREFLIGHT=eligible; owner terminal authorization still required");return 0
        except Exception:print("LOCAL_TOPOLOGY_PREFLIGHT=blocked");return 2
        finally:read.close()
    if a.preflight:
        if a.run or a.run_local or not a.station_device or not a.wired_device:
            p.error("read-only preflight requires exact station and wired device")
        net=load_network();read=net.PrivateBus()
        try:
            net.StationFence(read,a.wired_device,a.station_device)
            print("TOPOLOGY_PREFLIGHT=eligible",flush=True);return 0
        except Exception:
            print("TOPOLOGY_PREFLIGHT=blocked",flush=True);return 2
        finally: read.close()
    if a.review_schema_on_reject and not a.run_local:p.error("schema review is approved local-owner mode only")
    if a.honor_ble_protected and not a.run_local:p.error("Honor BLE-protected exact variant is local owner mode only")
    if a.allow_ssid_psk_candidate and not (a.run_local and a.honor_ble_protected):p.error("SSID/PSK candidate requires explicit local Honor mode")
    if a.run and a.run_local:p.error("choose remote guarded or local owner mode, not both")
    if (a.run or a.run_local) and not (a.run_local and
            (a.allow_private_secret_agent!=a.allow_private_p2p_helper)):
        p.error("choose exactly one explicit local owner network mode")
    if a.allow_private_p2p_helper and not (a.run_local and a.honor_ble_protected and not a.allow_ssid_psk_candidate):
        p.error("private P2P helper requires local exact Honor mode, no SSID fallback")
    if not a.run and not a.run_local:
        print("Dry run: no pairing, wireless, files or network.");return 0
    if not all((a.confirm_owner_device,a.allow_local_wifi_mac_disclosure,a.allow_authenticated_p2p_decode,
                a.allow_wifi_interruption,a.allow_session_gateway_candidate,a.approve_known_test_file)):
        p.error("six explicit owner trial authorizations required")
    if not all((a.station_device,a.decoder,a.receiver,a.fixture_name,a.fixture_sha256)) or (a.run and not a.wired_device):
        p.error("exact devices, private executables and expected local fixture required")
    if not all(Path(x).is_absolute() and Path(x).is_file() for x in (a.decoder,a.receiver)):
        p.error("absolute built executables required")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}",a.fixture_name) or not re.fullmatch(r"[0-9a-fA-F]{64}",a.fixture_sha256) or a.fixture_size is None or not 0<=a.fixture_size<=4*1024*1024:
        p.error("only bounded pre-known test fixture supported")
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    if a.allow_private_p2p_helper:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"docs/ns-review"))
        from p2p_process_hardening import protect_current_process
        if not protect_current_process():p.error("local process hardening failed")
    net=load_network()
    # Remote mode keeps the existing fail-closed wired continuity guard.
    # Local mode requires the owner to consent at a physically local graphical
    # session terminal, because there may be no surviving network connection.
    journal=None
    if a.run_local:
        if not owner_local_terminal():
            p.error("local mode requires owner-operated local graphical-session terminal")
        # Only read-only preflight before the child selects a phone and displays
        # one complete owner-consent prompt. No advertisement or credentials
        # are allowed before that prompt succeeds.
        read=net.PrivateBus()
        try:
            # Snapshot availability and existing checkpoint checks before any
            # GATT advertisement; real rollback baseline is recaptured later.
            net.require(read.prop(a.station_device,net.DEV,"DeviceType")==2 and
                        read.prop(a.station_device,net.DEV,"State") in (30,100) and
                        not read.prop(net.ROOT,net.NM,"Checkpoints"))
            net._local_snapshot(read)
            if a.allow_private_secret_agent:net._runtime_profile_directory()
            if a.honor_ble_protected:
                iface=read.prop(a.station_device,net.DEV,"Interface")
                net.RouteFence(iface)
                net.require(any(net.phy_supports(iface,f) for f in (2412,2437,2462,5180,5745)))
        finally:read.close()
        print("LOCAL_TOPOLOGY_PREFLIGHT=eligible",flush=True)
    else:
        read=net.PrivateBus()
        try:net.StationFence(read,a.wired_device,a.station_device)
        finally:read.close()
        print("TOPOLOGY_PREFLIGHT=eligible",flush=True)
    # No secret data in stdout. Dedicated private datagram delivered from the
    # Rust decoder, via inherited descriptor; never routed through argv/files.
    result,peer=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
    gatt=None;receiver=None;output=None;helper=None;helper_read=None
    buf=bytearray(128)
    try:
        script=Path(__file__).with_name("native-share-auth-gatt.py")
        cmd=["/usr/bin/python3","-u",str(script),"--run","--confirm-owner-device",
             "--allow-local-wifi-mac-disclosure","--allow-authenticated-p2p-decode",
             "--allow-trial-transfer","--trial-handoff-fd",str(peer.fileno()),"--decoder",a.decoder]
        if a.run_local:
            cmd += ["--pick-paired-device","--owner-trial-confirmation",
                    "--trial-fixture-name",a.fixture_name,"--trial-fixture-size",str(a.fixture_size)]
            if a.allow_ssid_psk_candidate:cmd.append("--allow-ssid-psk-candidate")
            if a.allow_private_secret_agent:cmd.append("--allow-private-secret-agent")
            if a.allow_private_p2p_helper:cmd.append("--allow-private-p2p-helper")
        if a.review_schema_on_reject:cmd.append("--allow-local-schema-review")
        if a.honor_ble_protected:cmd.append("--allow-honor-ble-protected")
        gatt=subprocess.Popen(cmd,pass_fds=(peer.fileno(),),close_fds=True)
        peer.close()
        until=time.monotonic()+100
        while not select.select([result],[],[],.25)[0]:
            if gatt.poll() is not None or time.monotonic()>=until:
                raise ValueError()
        n=result.recv_into(buf)
        local_mac=disclosed_mac_frame(buf,n)
        buf[:]=b"\0"*len(buf)
        if a.allow_private_p2p_helper:
            # Independent mode: installed fixed root helper is required before
            # BLE advertisement. No existing STA fallback in this mode.
            modules=Path(__file__).resolve().parents[1]/"docs/ns-review"
            sys.path.insert(0,str(modules))
            import p2p_parent_helper,single_phy_handoff
            helper_read=net.PrivateBus()
            nm_handoff=single_phy_handoff.NMHandoff(net,helper_read,a.station_device)
            baseline=nm_handoff.snapshot()
            if baseline[1][2]!=local_mac:raise ValueError()
            helper=p2p_parent_helper.ParentHelper(armed=True,owner_local=owner_local_terminal,
                                device=a.station_device,peer=None)
            helper.prepare(baseline[1])
            if result.send(b"GO1")!=3:raise ValueError()
            until=min(time.monotonic()+40,helper.deadline-45)
            print("P2P_PRIVATE_HELPER_READY",flush=True)
        # No transfer starts from the MAC preface alone; require the authenticated
        # decoder's independent subsequent datagram.
        while not select.select([result],[],[],.25)[0]:
            if gatt.poll() is not None or time.monotonic()>=until:raise ValueError()
        n=result.recv_into(buf)
        ssid,psk,mac,port,freq=parameter_frame(buf,n,a.honor_ble_protected)
        buf[:]=b"\0"*len(buf)
        # The local child sends a parameter frame only after device selection
        # and the one explicit confirmation. Create no status files on cancel.
        if a.run_local:journal=local_journal(net)
        print("AUTHENTICATED_PARAMETERS=validated; temporary session candidate only",flush=True)
        # Absolutely no guessed IPv4, DNS, global Wi-Fi profile or direct socket
        # path. Cached SSID+BSSID and returned DHCP private gateway must match
        # the guarded lease. This does not authenticate the server's certificate.
        if a.allow_private_p2p_helper:
            # Read-only exact AP target lookup, existing verified BLE data,
            # before any ownership release. No candidate/name-only matching.
            binding=net.find_honor_binding(helper_read,a.station_device,ssid,mac,freq,
                    allow_active_scan=True,allow_unspecified_frequency=True,allow_ssid_psk_candidate=False,
                    topology_guard=lambda:nm_handoff.snapshot_live_matches(baseline))
            helper.peer={"ssid_hex":ssid.hex(),"psk":psk,"offered_mac":mac,"ap_bssid":binding.bssid,
                    "frequency":binding.frequency,"port":port,"allow_directed_scan":True,
                    "allow_gateway_candidate":True}
            print("NETWORK_AP_MATCH=verified",flush=True)
            trial_context=single_phy_handoff.handoff(nm_handoff,helper,armed=True,owner_local=owner_local_terminal,
                    local_mac=local_mac,journal=journal)
        else:
            trial_context=net.station_streams(armed=True,allow_wifi_interruption=True,device=a.station_device,wired=a.wired_device,
                 ssid=ssid,psk=psk,authenticated_bssid=mac,authenticated_host=None,
                 allow_session_gateway_candidate=True,port=port,local_journal=journal,frequency_mhz=freq,
                 allow_directed_scan=a.honor_ble_protected and freq is not None,
                 allow_scoped_route=a.honor_ble_protected and freq is not None,
                 allow_unspecified_frequency=a.honor_ble_protected and freq==0,
                 allow_ssid_psk_candidate=a.honor_ble_protected and freq is not None and a.allow_ssid_psk_candidate,
                 allow_private_secret_agent=a.allow_private_secret_agent,local_mac=local_mac)
        with trial_context as connect:
            psk=None  # release caller reference once the private agent has served it
            if (not a.allow_private_p2p_helper and not getattr(connect,"gateway_candidate",False)) or not connect.guard():
                raise ValueError()
            print("NETWORK_LEASE=verified",flush=True)
            output=tempfile.mkdtemp(prefix="ns01-personal-trial-")
            os.chmod(output,0o700)
            ctl,child_ctl=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
            try:
                cmd=[a.receiver,"--authorized-private-trial",str(child_ctl.fileno()),
                     a.fixture_name,str(a.fixture_size),a.fixture_sha256,output]
                receiver=subprocess.Popen(cmd,pass_fds=(child_ctl.fileno(),),close_fds=True)
                child_ctl.close()
                broker(ctl,receiver,connect,net.Refused)
            finally:
                stop_child(receiver)
                child_ctl.close();ctl.close()
        # Scope ended only after the original network was verified restored.
        print("TRIAL_RECEIVED="+output,flush=True)
        return 0
    except net.Refused as e:
        # Only internal fixed allowlist categories, never underlying error text.
        print("NETWORK_BLOCKED="+(e.code if e.code in net.CODES else "NetworkUnknown"),flush=True)
        if gatt is not None:print("GATT_CHILD_ALIVE_AT_NETWORK_OUTCOME="+str(gatt.poll() is None).lower(),flush=True)
        raise
    finally:
        stop_child(receiver);stop_child(gatt)
        if helper is not None:helper.stop_owned()
        if helper_read is not None:helper_read.close()
        result.close();peer.close();buf[:]=b"\0"*len(buf)
        if journal is not None:
            try:
                # If no network transaction ever began, mark that explicitly.
                # If interrupted/activation failed, leave pending for timed
                # NM checkpoint automatic rollback and later verification.
                if not journal.path.exists():journal.write("not_modified")
                print("ROLLBACK_STATUS="+str(journal.path),flush=True)
            except Exception:print("LOCAL_ROLLBACK_STATUS_UNAVAILABLE",flush=True)
        # Empty new private root only; never recursively remove unknown files.
        if output is not None:
            try: os.rmdir(output)
            except OSError: pass

if __name__=="__main__":
    try:
        for sig in (signal.SIGTERM,signal.SIGINT):
            signal.signal(sig,lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        raise SystemExit(main())
    except (Exception,KeyboardInterrupt):
        print("TRIAL_BLOCKED_OR_CANCELLED; no unsafe fallback",flush=True)
        raise SystemExit(2)
