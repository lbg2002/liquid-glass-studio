"""Root-owned privileged helper installation contract. No install or I/O at import.

The future package's *root-owned launcher* must perform this verification
before loading any Python module. Running it after importing an untrusted
module cannot establish trust. No user-supplied entry path or manifest path.
"""
import hashlib
import os
from pathlib import Path
import re
import stat

ROOT=Path("/usr/libexec/liquidsend-native-p2p")
FILES=frozenset(("helper.py","privileged_install_guard.py","p2p_helper_runtime.py","p2p_helper_ipc.py","p2p_owner_plan.py","p2p_hardware_certification.py","p2p_process_hardening.py","p2p_cleanup_budget.py","p2p_runtime_artifacts.py","p2p_parent_helper.py","private_supplicant_owner.py","isolated_p2p_control.py",
                 "p2p_ie_identity.py","private_wpa_ctrl.py","p2p_scoped_ip.py","p2p_ip_mutator.py","dhcp_lease_hook.py","helper_cleanup.py","base_iface_ipv6_guard.py","base_iface_ipv6_state.py","same_base_p2p.py","same_base_helper_session.py","p2p_calibration_ipv4.py","p2p_calibration_go.py","p2p_calibration_netlink.py","p2p_l2_measurement.py","p2p_l2_runtime.py","p2p_local_seat.py"))

class Refused(RuntimeError):pass

def must(ok,code):
    if not ok:raise Refused(code)

def _trusted_parents(path):
    for ancestor in reversed(path.parents):
        st=os.lstat(ancestor)
        must(st.st_uid==0 and stat.S_ISDIR(st.st_mode) and not st.st_mode&0o022,"InstallParentUnsafe")

def _read_trusted(path,max_size):
    _trusted_parents(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        st=os.fstat(fd)
        must(st.st_uid==0 and stat.S_ISREG(st.st_mode) and not st.st_mode&0o022 and
             st.st_nlink==1 and st.st_size<=max_size,"InstallFileUnsafe")
        data=b""
        while len(data)<=max_size:
            row=os.read(fd,min(65536,max_size+1-len(data)))
            if not row:break
            data+=row
        must(len(data)<=max_size,"InstallFileUnsafe")
        return data
    finally:os.close(fd)

def _manifest(raw):
    try:rows=raw.decode("ascii").splitlines()
    except UnicodeError:raise Refused("ManifestInvalid") from None
    expected={}
    for row in rows:
        m=re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+)",row)
        must(m is not None and m[2] in FILES and m[2] not in expected,"ManifestInvalid")
        expected[m[2]]=m[1]
    must(set(expected)==FILES,"ManifestInvalid")
    return expected

def verify_install():
    """Only fixed root-owned package directory; no paths from IPC/argv."""
    must(os.geteuid()==0,"PrivilegeRequired")
    try:
        manifest=_manifest(_read_trusted(ROOT/"SHA256SUMS",4096))
        for name,digest in manifest.items():
            must(hashlib.sha256(_read_trusted(ROOT/name,1024*1024)).hexdigest()==digest,"InstallHashMismatch")
        return True
    except Refused:raise
    except Exception:raise Refused("InstallUnavailable") from None
