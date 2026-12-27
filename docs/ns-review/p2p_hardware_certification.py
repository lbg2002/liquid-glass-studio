"""Independent hardware certification gate. This package NEVER writes a
certificate, and does not include one. A separate owner-authorized isolated
hardware and failure-recovery validation must produce the evidence before
any single-PHY host-namespace live trial; a source-code argument is not proof.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from privileged_install_guard import _trusted_parents,_read_trusted

CERT=Path("/var/lib/liquidsend-native-p2p/verified-base.json")
POLICY="owner-authorized-isolated-v2"
KEYS={"version","policy","identity","same_base_p2p_client","no_new_data_iface","ipv6_ra_prevented",
      "sigkill_restore","checkpoint_restore","host_isolation_prevented"}

def certification_present():
    """Unprivileged metadata only. Does not grant or create anything."""
    try:
        _trusted_parents(CERT)
        s=os.lstat(CERT)
        return stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1
    except Exception:return False

def _digest_trusted(path):
    executable=Path(path).resolve(strict=True)
    _trusted_parents(executable)
    st=os.lstat(executable)
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:raise ValueError()
    with executable.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def _identity(parts):
    return hashlib.sha256(json.dumps(parts,separators=(",",":")).encode()).hexdigest()

def hardware_identity(base):
    # Immutable for this session. Do not depend on the existence of the
    # admission certificate or transient interface MAC during cleanup.
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",base):raise ValueError()
    dev=(Path("/sys/class/net")/base/"device").resolve(strict=True)
    driver=(dev/"driver").resolve(strict=True)
    phy=(Path("/sys/class/net")/base/"phy80211").resolve(strict=True)
    boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if not re.fullmatch(r"[0-9a-f-]{36}",boot):raise ValueError()
    return _identity([os.uname().release,boot,str(dev),str(driver),str(phy)])

def runtime_identity(base):
    # Admission scope invalidates on boot, hardware/driver/firmware changes,
    # fixed helper source manifest or system control binaries changing.
    binaries=("/usr/sbin/wpa_supplicant","/usr/sbin/NetworkManager",
       "/usr/lib/systemd/systemd","/usr/sbin/ip","/usr/sbin/iw","/usr/bin/busybox",
       "/usr/sbin/ethtool","/usr/libexec/liquidsend-native-p2p/SHA256SUMS")
    digests=[_digest_trusted(x) for x in binaries]
    r=subprocess.run(["/usr/sbin/ethtool","-i",base],check=True,capture_output=True,text=True,timeout=2)
    details=dict(line.split(":",1) for line in r.stdout.splitlines() if ":" in line)
    info=[details.get(x,"").strip() for x in ("driver","version","firmware-version","bus-info")]
    if any(not x or len(x)>256 for x in info):raise ValueError()
    return _identity([hardware_identity(base),*digests,*info])

def verify_certificate(base):
    try:
        if os.geteuid()!=0 or not certification_present():return False
        def unique(pairs):
            result={}
            for k,v in pairs:
                if k in result:raise ValueError()
                result[k]=v
            return result
        obj=json.loads(_read_trusted(CERT,2048),object_pairs_hook=unique)
        return (type(obj) is dict and set(obj)==KEYS and type(obj["version"]) is int and obj["version"]==2 and obj["policy"]==POLICY and
                obj["identity"]==runtime_identity(base) and all(obj[k] is True for k in KEYS-{"version","policy","identity"}))
    except Exception:return False
