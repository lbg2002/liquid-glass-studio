"""Explicit isolated supplicant control adapter. Socket transport injection is
only for independently owned, dedicated PHY daemon with no-save config,
verified peer/BSSID and separate local supervisor. Importing performs no I/O.
Do NOT invoke against shared NetworkManager's wpa_supplicant.
"""
import hashlib
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass


class Blocked(RuntimeError): pass


def must(ok, code):
    if not ok: raise Blocked(code)


def addr(s):
    must(type(s) is str and bool(re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}',s)),
         'AddressInvalid')
    b=bytes.fromhex(s.replace(':',''))
    must(int.from_bytes(b,'big')!=0 and not b[0]&1,'AddressInvalid')
    return s.lower()


@dataclass(frozen=True,repr=False)
class Peer:
    ssid: bytes
    psk: bytes
    go_device: str
    go_bssid: str
    freq: int

    def fields(self):
        must(type(self.ssid) is bytes and self.ssid.startswith(b'DIRECT-')
             and 7<len(self.ssid)<=32,'SsidInvalid')
        must(type(self.psk) is bytes and all(32<=b<=126 for b in self.psk) and
             8<=len(self.psk)<=64,'PskInvalid')
        must(type(self.freq) is int and (2412<=self.freq<=2484 or 5180<=self.freq<=5885),
             'FrequencyInvalid')
        device=addr(self.go_device);bssid=addr(self.go_bssid)
        if len(self.psk)==64:
            must(bool(re.fullmatch(rb'[0-9a-fA-F]{64}',self.psk)),'PskInvalid')
            key=self.psk.lower()
        else:
            key=hashlib.pbkdf2_hmac('sha1',self.psk,self.ssid,4096,32).hex().encode()
        return device,bssid,key


def group_event(raw):
    """Only parse the fixed prefix and iface/role, never interpolate event
    content in error/log (supplicant can include PSK/passphrase)."""
    if type(raw) is not bytes or len(raw)>2048:return None
    m=re.match(rb'^(?:IFNAME=[A-Za-z0-9_.-]{1,15} )?(?:<\d+>)?P2P-GROUP-STARTED ([A-Za-z0-9_.-]{1,15}) (client|GO)(?: |$)',raw)
    if not m:return None
    return m.group(1).decode('ascii'),m.group(2).decode('ascii')


@contextmanager
def join(ctrl,peer,*,armed=False,owner_guard,verify_group,verify_clean,
         now=time.monotonic, timeout=20):
    """ctrl must be bound to the private owned daemon's *parent* socket and
    provide request(bytes)->bytes, event(deadline)->bytes|None, terminate_owned().
    The supervisor must have separately certified exact owned PHY and
    update_config=0, no other interfaces/networks; guard checks before each
    request. Feature remains disabled until that real ownership adapter exists.
    """
    must(armed is True and owner_guard() is True,'Unarmed')
    dev,bssid,key=peer.fields()
    nid=None;group=None
    def req(command,expect=True):
        must(owner_guard() is True,'OwnerLost')
        try: out=ctrl.request(command)
        except Exception:raise Blocked('ControlError') from None
        must(type(out) is bytes and len(out)<=8192,'ControlReplyInvalid')
        out=out.strip()
        if expect:must(out==b'OK','ControlRejected')
        return out
    try:
        # Private daemon must start blank: no foreign profile can be selected.
        listing=req(b'LIST_NETWORKS',False)
        must(listing==b'network id / ssid / bssid / flags','ForeignNetworks')
        n=req(b'ADD_NETWORK',False)
        must(bool(re.fullmatch(rb'0|[1-9][0-9]{0,6}',n)),'NetworkIdInvalid')
        nid=n
        for k,v in ((b'ssid',peer.ssid.hex().encode()),(b'bssid',dev.encode()),
                    (b'key_mgmt',b'WPA-PSK'),(b'proto',b'RSN'),(b'psk',key),
                    (b'mode',b'0'),(b'disabled',b'2')):
            req(b'SET_NETWORK '+nid+b' '+k+b' '+v)
        key=None
        # persistent=ID selects the *known credentials* record, not open WPS
        # enrollment. go_bssid option is mandatory; unsupported build fails.
        req(b'P2P_GROUP_ADD persistent='+nid+b' freq='+str(peer.freq).encode()+
            b' go_bssid='+bssid.encode())
        end=now()+timeout
        while now()<end:
            must(owner_guard() is True,'OwnerLost')
            event=ctrl.event(end)
            if event is None:break
            parsed=group_event(event)
            if parsed:
                iface,role=parsed
                # The BSSID names the data interface. The event must also
                # agree with the independently parsed GO device address.
                devices=re.findall(rb'(?:^| )go_dev_addr=([^ ]*)',event)
                frequencies=re.findall(rb'(?:^| )freq=([^ ]*)',event)
                event=None
                must(role=='client' and len(devices)==1 and devices[0].lower()==dev.encode()
                     and frequencies==[str(peer.freq).encode()] and verify_group(iface,peer) is True,
                     'GroupIdentityMismatch')
                group=iface
                # Remove only the temporary credential entry; the group owns
                # its current session keys separately.
                req(b'REMOVE_NETWORK '+nid);nid=None
                must(verify_group(iface,peer) is True,'GroupIdentityMismatch')
                yield iface
                return
        raise Blocked('GroupJoinTimeout')
    finally:
        key=None
        # No global commands on owner loss. Exact group PID/daemon termination
        # is the last-resort cleanup, with watchdog in actual integration.
        try:
            if owner_guard() is True:
                if group: req(b'P2P_GROUP_REMOVE '+group.encode())
                if nid is not None:req(b'REMOVE_NETWORK '+nid)
        finally:
            ctrl.terminate_owned()
            must(verify_clean() is True,'CleanupUnverified')


def go_device_from_ie(ies,ssid):
    """Extract a single internally consistent GO-device identity and exact
    SSID from the targeted BSS IE chain; no guessing from MAC bit patterns."""
    from p2p_ie_identity import matches_go,OUI
    must(type(ies) is bytes and len(ies)<=8192,'BssIeInvalid')
    pos=0;fragment=[];ssids=[]
    while pos<len(ies):
        must(pos+2<=len(ies),'BssIeInvalid')
        n,size=ies[pos:pos+2];pos+=2
        must(pos+size<=len(ies),'BssIeInvalid')
        x=ies[pos:pos+size];pos+=size
        if n==0:ssids.append(x)
        elif n==221 and x.startswith(OUI):fragment.append(x[4:])
    must(ssids==[ssid],'BssSsidMismatch')
    p=b''.join(fragment);pos=0;ids=[]
    while pos<len(p):
        must(pos+3<=len(p),'BssIeInvalid')
        n=p[pos];size=int.from_bytes(p[pos+1:pos+3],'little');pos+=3
        must(pos+size<=len(p),'BssIeInvalid')
        x=p[pos:pos+size];pos+=size
        if n in (3,13,15):
            must(len(x)>=6,'BssGoIdentityMissing');ids.append(x[:6])
    must(bool(ids) and len(set(ids))==1,'BssGoIdentityMissing')
    dev=ids[0]
    must(matches_go(ies,dev,ssid),'BssGoIdentityConflict')
    return addr(':'.join('%02x'%b for b in dev))


def targeted_bss(ctrl,*,ssid,bssid,offered_mac,freq,owner_guard,
                 allow_directed_scan=False,now=time.monotonic):
    """Query one *exact* BSS object of the isolated supplicant. If unavailable
    or stale and separately authorized, request one SSID/freq directed scan.
    Never list other networks/APs; do not log raw control messages.
    """
    target=addr(bssid);offered=addr(offered_mac)
    must(type(ssid) is bytes and ssid.startswith(b'DIRECT-') and 7<len(ssid)<=32,'SsidInvalid')
    must(type(freq) is int and (2412<=freq<=2484 or 5180<=freq<=5885),'FrequencyInvalid')
    must(owner_guard() is True,'OwnerLost')
    def req(cmd):
        must(owner_guard() is True,'OwnerLost')
        try:r=ctrl.request(cmd)
        except Exception:raise Blocked('ControlError') from None
        must(type(r) is bytes and len(r)<=32768,'ControlReplyInvalid')
        return r
    def one():
        raw=req(b'BSS '+target.encode())
        if not raw or raw.strip()==b'FAIL':return None
        rows={}
        for line in raw.splitlines():
            k,sep,val=line.partition(b'=')
            if not sep:continue
            if k in (b'bssid',b'freq',b'flags',b'ie',b'age'):
                must(k not in rows,'BssDuplicateField');rows[k]=val
        must(all(k in rows for k in (b'bssid',b'freq',b'flags',b'ie',b'age')),'BssFieldMissing')
        try:
            actual=addr(rows[b'bssid'].decode('ascii'));actual_freq=int(rows[b'freq'])
            age=int(rows[b'age']);ie=bytes.fromhex(rows[b'ie'].decode('ascii'))
        except (ValueError,UnicodeError):raise Blocked('BssFieldInvalid') from None
        must(actual==target and actual_freq==freq,'BssEndpointMismatch')
        must(b'WPA2-PSK' in rows[b'flags'] and b'CCMP' in rows[b'flags'],'BssRsnMismatch')
        if not 0<=age<=5:return None
        dev=go_device_from_ie(ie,ssid)
        # When the authenticated BLE field gives AP address rather than GO
        # device, derive device from corroborating GO IEs, not equality guess.
        must(offered in (actual,dev),'BssOfferedIdentityMismatch')
        return dev
    found=one()
    if found:return found
    must(allow_directed_scan is True,'ScanNotAuthorized')
    must(req(b'SCAN freq='+str(freq).encode()+b' ssid '+ssid.hex().encode()).strip()==b'OK','ScanRejected')
    end=now()+7
    while now()<end:
        must(owner_guard() is True,'OwnerLost')
        e=ctrl.event(end)
        if e is None:break
        if re.match(rb'^(?:<\d+>)?CTRL-EVENT-SCAN-RESULTS(?: |$)',e):
            found=one()
            if found:return found
            break
    raise Blocked('BssNotFound')
