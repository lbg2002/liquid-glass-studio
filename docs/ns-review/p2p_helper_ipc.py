"""Bounded private locally-authorized helper IPC. No network or privilege I/O
on import. Fixed commands, no general command execution or input paths.
"""
import array
import json
import re
import socket
import struct
import time

class Blocked(RuntimeError):pass
def must(ok,code):
    if not ok:raise Blocked(code)

def _obj(raw):
    def unique(pairs):
        d={}
        for k,v in pairs:
            must(k not in d,"IpcDuplicate");d[k]=v
        return d
    try:
        must(type(raw) is bytes and 0<len(raw)<=512,"IpcShape")
        return json.loads(raw.decode("ascii"),object_pairs_hook=unique)
    except Blocked:raise
    except Exception:raise Blocked("IpcShape") from None

def mac(s):
    must(type(s) is str and bool(re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}",s)),"IpcMac")
    b=bytes.fromhex(s.replace(":",""))
    must(any(b) and not b[0]&1,"IpcMac")
    return s.upper()

def parse_prepare(raw):
    d=_obj(raw)
    must(type(d) is dict and set(d)=={"device","base","index","local_mac"},"IpcPrepare")
    must(type(d["device"]) is str and re.fullmatch(r"/org/freedesktop/NetworkManager/Devices/[0-9]+",d["device"]) and
         type(d["base"]) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",d["base"]) and d["base"] not in ("lo","all","default") and
         type(d["index"]) is int and d["index"]>1,"IpcPrepare")
    d["local_mac"]=mac(d["local_mac"])
    return d

def parse_join(raw):
    d=_obj(raw)
    must(type(d) is dict and set(d)=={"ssid_hex","psk","offered_mac","ap_bssid","frequency","port","allow_directed_scan","allow_gateway_candidate"},"IpcJoin")
    must(type(d["ssid_hex"]) is str and bool(re.fullmatch(r"[0-9a-f]{16,64}",d["ssid_hex"])) and len(d["ssid_hex"])%2==0,"IpcJoin")
    ssid=bytes.fromhex(d.pop("ssid_hex"));must(ssid.startswith(b"DIRECT-") and len(ssid)<=32,"IpcJoin")
    secret=d["psk"]
    must(type(secret) is str and 8<=len(secret)<=64 and secret.isascii() and all(32<=ord(x)<=126 for x in secret) and
         (len(secret)!=64 or re.fullmatch(r"[0-9A-Fa-f]{64}",secret)),"IpcJoin")
    freq=d["frequency"]
    must(type(freq) is int and ((2412<=freq<=2472 and (freq-2412)%5==0) or freq==2484 or
         (5180<=freq<=5320 and (freq-5180)%20==0) or (5500<=freq<=5720 and (freq-5500)%20==0) or
         (5745<=freq<=5885 and (freq-5745)%20==0)),"IpcJoin")
    must(type(d["port"]) is int and 0<d["port"]<65536 and type(d["allow_directed_scan"]) is bool and
         type(d["allow_gateway_candidate"]) is bool,"IpcJoin")
    d["ssid"]=ssid;d["psk"]=secret.encode("ascii")
    d["offered_mac"]=mac(d["offered_mac"]);d["ap_bssid"]=mac(d["ap_bssid"])
    return d

def encode_obj(d):
    data=json.dumps(d,separators=(",",":"),ensure_ascii=True).encode()
    must(len(data)<=512,"IpcShape")
    return data

# Deliberately finite public diagnostics. Unknown exceptions are not reported
# by text; no raw supplicant event, config, address, path or secret is emitted.
ERROR_CODES=frozenset(('AddressInvalid', 'BaseNotDownOwned', 'BaseNotOwned', 'BaseTypeUnexpected', 'BssDuplicateField', 'BssEndpointMismatch', 'BssFieldInvalid', 'BssFieldMissing', 'BssGoIdentityConflict', 'BssGoIdentityMissing', 'BssIeInvalid', 'BssNotFound', 'BssOfferedIdentityMismatch', 'BssRsnMismatch', 'BssSsidMismatch', 'CleanupAddressConflict', 'CleanupAddressFailed', 'CleanupConflict', 'CleanupInterfaceGone', 'CleanupInterfaceReused', 'CleanupInterfaceUnowned', 'CleanupRouteConflict', 'CleanupRouteFailed', 'CleanupRuleConflict', 'CleanupRuleFailed', 'CleanupUnowned', 'CleanupUnverified', 'ControlAttachFailed', 'ControlClosed', 'ControlCommandInvalid', 'ControlCredentialsMissing', 'ControlDirectoryReplaced', 'ControlError', 'ControlEventDeadlineInvalid', 'ControlOwnerMismatch', 'ControlPathTooLong', 'ControlPathUnavailable', 'ControlPathUnsafe', 'ControlPeerMismatch', 'ControlReceiveFailed', 'ControlRejected', 'ControlReplyInvalid', 'ControlSendFailed', 'ControlSocketReplaced', 'ControlTimeout', 'ControlUnexpectedEvent', 'ControlUnexpectedReply', 'DeviceInvalid', 'DeviceNotUnique', 'DhcpTimeout', 'ExclusiveLeaseLost', 'ExclusiveLeaseRequired', 'ForeignNetworks', 'ForeignPhyInterface', 'FrequencyInvalid', 'GroupCleanupUnverified', 'GroupIdentityMismatch', 'GroupJoinTimeout', 'GroupLeaseInvalid', 'GroupNotCompleted', 'GroupStatusInvalid', 'HookUnsafe', 'HostIpv6Changed', 'InitialDeviceUnverified', 'InstallFileUnsafe', 'InstallHashMismatch', 'InstallParentUnsafe', 'InstallUnavailable', 'Interface', 'InterfaceInvalid', 'InvalidCommand', 'IpCleanupUnverified', 'IpConflict', 'IpInterfaceChanged', 'IpMutationFailed', 'IpPreflight', 'IpRouteVerify', 'IpcClosed', 'IpcDuplicate', 'IpcJoin', 'IpcMac', 'IpcPeerCredentials', 'IpcPeerMismatch', 'IpcPrepare', 'IpcSend', 'IpcShape', 'IpcSocket', 'IpcTimeout', 'Ipv6CleanupConflict', 'Ipv6CleanupUnowned', 'Ipv6GuardFailed', 'Ipv6GuardUnarmed', 'Ipv6PlanInvalid', 'Ipv6PlanWrite', 'Ipv6RestoreUnverified', 'Ipv6ScopeInvalid', 'Ipv6StateUnknown', 'JoinRequired', 'LeaseAddress', 'LeaseCandidateUnauthorized', 'LeaseDuration', 'LeaseGateway', 'LeasePeerMismatch', 'LeaseRange', 'LeaseShape', 'LinkInvalid', 'LocalMacChanged', 'LocalOwnerRequired', 'ManifestAddress', 'ManifestDirectory', 'ManifestFile', 'ManifestInvalid', 'ManifestShape', 'ManifestWrite', 'NetworkIdInvalid', 'NmOwnershipNotReleased', 'NotSameBaseP2pClient', 'OwnerLost', 'OwnerPlanInvalid', 'OwnerPlanWrite', 'PeerIdentityConflict', 'PhyUnavailable', 'PrepareRequired', 'PrivateConfigRejected', 'PrivateConfigUnverified', 'PrivateControlChanged', 'PrivateControlUnarmed', 'PrivateControlUnavailable', 'PrivateControlUnsafe', 'PrivateEventFailed', 'PrivateSupplicantNotReady', 'PrivilegeRequired', 'PrivilegedP2pUnarmed', 'PskInvalid', 'ReadbackShape', 'ReadbackTooLarge', 'ReadbackUnavailable', 'RuntimeDirectoryUnsafe', 'ScanNotAuthorized', 'ScanRejected', 'ServiceOwnerUnverified', 'SharedOwnershipNotReleased', 'SharedOwnershipUnobservable', 'SingleBaseNotAuthorizedOrProven', 'SocketBindingFailed', 'SsidInvalid', 'SupervisorExpired', 'SupervisorUnverified', 'SupplicantVersionUnverified', 'Unarmed', 'UnexpectedFd', 'UnexpectedGroupDataInterface', 'UnknownFailure','HardwareCertificationMissing', 'WatchdogMissing','CalibrationUnarmed','CalibrationLocalControlRequired','CalibrationWiredRequired','CalibrationPeerInvalid','CalibrationTimeout','CalibrationObserverUnverified','CalibrationCleanupUnverified','CalibrationForwardingState','CalibrationForwardingRestore','CalibrationForeignStation','CalibrationForeignGo','CalibrationCrossConnect','CalibrationGoStart','CalibrationGoNotVerified','CalibrationBaseHasAddress','CalibrationGroupUnverified','CalibrationGoFields','ProcessHardeningFailed'))

def fixed_error(exc):
    reason=str(exc)
    return reason if reason in ERROR_CODES else "UnknownFailure"

def error_frame(exc):
    return b"E:"+fixed_error(exc).encode("ascii")

def parse_error(raw):
    if not raw.startswith(b"E:"):return None
    try:code=raw[2:].decode("ascii")
    except UnicodeError:code="UnknownFailure"
    return code if code in ERROR_CODES else "UnknownFailure"


class Channel:
    def __init__(self,sock,verify_sender=None):
        must(sock.family==socket.AF_UNIX and sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_SEQPACKET,"IpcSocket")
        self.sock=sock
        self.verify_sender=verify_sender
        self.sock.set_inheritable(False)
        self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
    def peercred(self):
        return struct.unpack("3i",self.sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
    def recv(self,deadline):
        left=deadline-time.monotonic();must(left>0,"IpcTimeout")
        self.sock.settimeout(left)
        try:data,anc,flags,_=self.sock.recvmsg(513,socket.CMSG_SPACE(struct.calcsize("i"))+socket.CMSG_SPACE(struct.calcsize("3i")),socket.MSG_CMSG_CLOEXEC)
        except TimeoutError:raise Blocked("IpcTimeout") from None
        fds=[];creds=[]
        for level,kind,val in anc:
            if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                a=array.array("i");a.frombytes(val[:len(val)//a.itemsize*a.itemsize]);fds.extend(a)
            elif level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS:creds.append(val)
        try:
            must(not flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) and len(data)<=513 and len(fds)<=1,"IpcShape")
            if not data:raise Blocked("IpcClosed")
            must(len(creds)==1 and len(creds[0])==struct.calcsize("3i"),"IpcPeerCredentials")
            pid,uid,gid=struct.unpack("3i",creds[0])
            if self.verify_sender is not None:must(self.verify_sender(pid,uid,gid) is True,"IpcPeerMismatch")
            fd=fds.pop() if fds else None
            if fd is not None:
                import os
                os.set_inheritable(fd,False)
            return data,fd
        finally:
            import os
            for fd in fds:os.close(fd)
    def send(self,data,fd=None):
        must(type(data) is bytes and 0<len(data)<=513,"IpcShape")
        self.sock.settimeout(2)
        anc=[] if fd is None else [(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array("i",[fd]))]
        must(self.sock.sendmsg([data],anc)==len(data),"IpcSend")
    def close(self):self.sock.close()
