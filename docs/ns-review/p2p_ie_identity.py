"""Offline parser for public Wi-Fi Direct vendor information elements.
No scan or radio operations. Never log input. P2P ID is an AP candidate
binding, not authenticated TLS identity."""
import re

def require(condition):
    # Keep the privileged IE decoder independent of user-side NM code.
    if not condition:
        raise ValueError("BssIeInvalid")

OUI=b'\x50\x6f\x9a\x09'


def matches_go(ies,peer,ssid):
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
        return bool(evidence) and all(x==peer for x in evidence)
    except Exception:return False


def supplicant_go_bssid(bus,iface,nm_candidate_bssid,ssid,peer):
    """Only inspect BSS already cached by same selected supplicant interface.
    bus is PrivateBus; use same private Gio connection but addressed to
    supplicant's verified unique owner. No scan/activation. Returns bool."""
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
                    matches.append(bytes(prop(bss,svc+".BSS","IEs")))
        return len(matches)==1 and matches_go(matches[0],device,ssid)
    except Exception:return False
