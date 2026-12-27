"""Dedicated test-GO transaction on an already isolated, owned radio.

No shared wpa_supplicant socket, subprocess, namespace move, DHCP or
sysctl write. The independent privileged setup/cleanup lease remains an
external required adapter, not a boolean from the CLI. This module never
certifies the production host path and never serializes the test PSK.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import re
import shlex
import time
from isolated_p2p_control import addr,group_event,Blocked,must,Peer

@dataclass(frozen=True,repr=False)
class GoFixture:
    iface:str
    ssid:bytes
    psk:bytes
    device:str
    freq:int

def parse_go_event(raw,freq):
    parsed=group_event(raw)
    must(parsed is not None and parsed[1]=="GO","CalibrationGoRole")
    try:
        # stock P2P-GROUP-STARTED includes temporary passphrase, SSID and GO
        # device address; never print this raw event on parse failure.
        text=raw.decode("ascii")
        start=text.index("P2P-GROUP-STARTED ")
        words=shlex.split(text[start:])
        fields={}
        for word in words[3:]:
            k,sep,v=word.partition("=")
            must(sep and k not in fields,"CalibrationGoFields")
            fields[k]=v
        must(set(fields)=={"ssid","freq","passphrase","go_dev_addr"} and int(fields["freq"])==freq,
             "CalibrationGoFields")
        ssid=fields["ssid"].encode("ascii");psk=fields["passphrase"].encode("ascii")
        must(bool(re.fullmatch(rb"DIRECT-[A-Za-z0-9]{2}[ -~]{0,23}",ssid)) and
             8<=len(psk)<=63 and all(32<=b<=126 for b in psk),"CalibrationGoFields")
        return GoFixture(parsed[0],ssid,psk,addr(fields["go_dev_addr"]),freq)
    except Exception:raise Blocked("CalibrationGoFields") from None

@contextmanager
def test_go(ctrl,*,armed=False,lease,frequency,now=time.monotonic,timeout=15):
    """A single autonomous ephemeral GO. lease must prove isolated namespace,
    exclusive device ownership and independent watchdog+cleanup before any
    command. It supplies independently observed P2P-GO type/census and actual
    BSSID, and a private one-time credential channel outside this module.
    No host namespace admission or permanent certificate is emitted.
    """
    must(armed is True and lease.isolated_owned() is True and lease.watchdog_ready() is True,
         "CalibrationUnarmed")
    must(type(frequency) is int and frequency in (2412,2437,2462) and 0<timeout<=15,
         "CalibrationFrequency")
    iface=None
    def request(cmd,expect=b"OK"):
        must(lease.isolated_owned() is True,"CalibrationOwnerLost")
        try:reply=ctrl.request(cmd).strip()
        except Exception:raise Blocked("CalibrationControl") from None
        must(type(reply) is bytes and len(reply)<=2048 and reply==expect,"CalibrationControl")
    try:
        request(b"LIST_NETWORKS",b"network id / ssid / bssid / flags")
        request(b"SET update_config 0");request(b"GET update_config",b"0")
        # no 'persistent' flag, no WPS/PBC/Internet/bridge/dhcp.
        request(b"P2P_GROUP_ADD freq="+str(frequency).encode("ascii"))
        end=now()+timeout
        while now()<end:
            must(lease.isolated_owned() is True,"CalibrationOwnerLost")
            raw=ctrl.event(end)
            if raw is None:break
            if group_event(raw) is None:continue
            fixture=parse_go_event(raw,frequency);raw=None
            iface=fixture.iface
            # Independent observation rejects any other data interface,
            # forwarding/DHCP/RA, or route to normal networks.
            bssid=lease.verify_go(fixture.iface,fixture.ssid,fixture.device,fixture.freq)
            must(type(bssid) is str,"CalibrationGoNotVerified")
            peer=Peer(fixture.ssid,fixture.psk,fixture.device,addr(bssid),fixture.freq)
            fixture=None
            yield peer
            return
        raise Blocked("CalibrationGoTimeout")
    finally:
        try:
            if iface is not None and lease.isolated_owned() is True:
                request(b"P2P_GROUP_REMOVE "+iface.encode("ascii"))
        finally:
            ctrl.terminate_owned()
            must(lease.cleaned() is True,"CalibrationCleanupUnverified")
