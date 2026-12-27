"""Fixed installed root helper's distinct L2-measurement wire.
No production certificate, no file/socket delegation, no data-plane code.
Real operation is explicit local user and systemd/polkit only.
"""
import os
import socket
import struct
import time
from p2p_helper_ipc import Channel,Blocked,must,parse_prepare,parse_join,encode_obj,_obj,mac,error_frame
from p2p_helper_runtime import _recv,_device_managed,_source_gate,_local_uid
from private_supplicant_owner import supervised_deadline,shared_released
from p2p_owner_plan import write_owner
from p2p_hardware_certification import hardware_identity
from p2p_process_hardening import protect_current_process
from p2p_l2_measurement import l2_session,wired_carrier,base_detached
from p2p_local_seat import local_seat
from isolated_p2p_control import Peer,addr

def parse_role(raw):
    d=_obj(raw)
    must(type(d) is dict and set(d) in ({"role","prepare","measurement_only","user_approved_risk"},{"role","prepare","measurement_only","user_approved_risk","unwired_go"}) and
         d["role"] in ("GO","client") and d["measurement_only"] is True and d["user_approved_risk"] is True,
         "CalibrationUnarmed")
    unwired=d.get("unwired_go",False)
    must(type(unwired) is bool and (not unwired or d["role"]=="GO"),"CalibrationUnarmed")
    return d["role"],parse_prepare(encode_obj(d["prepare"])),unwired

def peer_from_wire(raw):
    d=_obj(raw)
    must(type(d) is dict and set(d)=={"ssid_hex","psk","go_device","go_bssid","frequency"} and d["frequency"]==2412,"CalibrationPeerInvalid")
    parsed=parse_join(encode_obj({"ssid_hex":d["ssid_hex"],"psk":d["psk"],"offered_mac":d["go_device"],"ap_bssid":d["go_bssid"],
         "frequency":d["frequency"],"port":1,"allow_directed_scan":True,"allow_gateway_candidate":False}))
    p=Peer(parsed["ssid"],parsed["psk"],addr(parsed["offered_mac"]),addr(parsed["ap_bssid"]),parsed["frequency"])
    p.fields()
    return p

def peer_wire(p):
    return encode_obj({"ssid_hex":p.ssid.hex(),"psk":p.psk.decode("ascii"),"go_device":p.go_device,"go_bssid":p.go_bssid,"frequency":p.freq})

def serve_measurement(_sock=None,*,session_factory=l2_session):
    if _sock is None:must(protect_current_process() is True,"ProcessHardeningFailed")
    directory,deadline=supervised_deadline()
    must(_source_gate(),"SupplicantVersionUnverified")
    channel=Channel(socket.socket(fileno=os.dup(0)) if _sock is None else _sock)
    try:
        pid,uid,gid=channel.peercred()
        must(uid>0 and pid>1,"LocalOwnerRequired")
        channel.verify_sender=lambda p,u,g:(p,u,g)==(pid,uid,gid)
        raw=_recv(channel,min(time.monotonic()+8,deadline))
        must(raw.startswith(b"M"),"CalibrationUnarmed")
        role,prep,unwired=parse_role(raw[1:])
        must(local_seat(pid,uid) if unwired else _local_uid(uid),"LocalOwnerRequired")
        control=lambda:local_seat(pid,uid) if unwired else wired_carrier()
        must(control(),"CalibrationLocalControlRequired" if unwired else "CalibrationWiredRequired")
        must(_device_managed(prep,True) and control() and base_detached(prep["base"],prep["index"]),"InitialDeviceUnverified")
        write_owner(directory,prep|{"hardware_identity":hardware_identity(prep["base"]),"calibration_role":role})
        channel.send(b"R"+struct.pack("!d",deadline))
        while time.monotonic()<deadline-20:
            raw=_recv(channel,deadline-20)
            if raw==b"Q":return 0
            if raw==b"C":
                channel.send(b"Y" if control() and shared_released(prep["device"],prep["base"],prep["index"],prep["local_mac"]) else b"N")
                continue
            must(control() and shared_released(prep["device"],prep["base"],prep["index"],prep["local_mac"]),"SharedOwnershipNotReleased")
            if role=="GO":
                must(raw.startswith(b"G"),"CalibrationPeerInvalid")
                expected=mac(raw[1:].decode("ascii"))
                must(expected!=prep["local_mac"],"PeerIdentityConflict")
                peer=expected
            else:
                must(raw.startswith(b"J"),"CalibrationPeerInvalid")
                peer=peer_from_wire(raw[1:])
                must(prep["local_mac"].lower() not in (peer.go_device,peer.go_bssid),"PeerIdentityConflict")
            raw=None
            def observer_ready():
                channel.send(b"O")
                return _recv(channel,min(time.monotonic()+5,deadline-10))==b"A"
            with session_factory(armed=True,role=role,peer=peer,observer_ready=observer_ready,allow_unwired_go=unwired,local_control=control,**prep) as session:
                peer=None
                channel.send(b"T"+peer_wire(session.fixture) if role=="GO" else b"L")
                while time.monotonic()<deadline-5:
                    must(control() and session.guard() is True,"CalibrationObserverUnverified")
                    cmd=_recv(channel,min(time.monotonic()+3,deadline-4))
                    if cmd==b"Q":break
                    if cmd==b"V":channel.send(b"Y" if session.guard() else b"N");continue
                    if cmd==b"W" and role=="GO":channel.send(b"Y" if session.associated() else b"N");continue
                    # No data connections/files/TLS or arbitrary commands.
                    raise Blocked("InvalidCommand")
                else:
                    raise Blocked("CalibrationTimeout")
            # Remain MainPID while the parent authenticates the completion
            # record. StopPost success alone cannot prove L2 observation.
            channel.send(b"D")
            must(_recv(channel,min(deadline,time.monotonic()+2))==b"X","InvalidCommand")
            return 0
        raise Blocked("CalibrationTimeout")
    except Exception as exc:
        try:channel.send(error_frame(exc))
        except Exception:pass
        return 2
    finally:channel.close()
