#!/usr/bin/python3
"""Separate genuine-P2P prototype. Default is completely inert.
Read-only preflight never calls NetworkManager Set, launches supplicant,
registers a secret agent, scans, connects, or requests privilege.
"""
import argparse
from pathlib import Path
import os
import re
import stat
import subprocess

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--preflight",action="store_true")
    a=p.parse_args()
    if not a.preflight:
        print("P2P_PROTOTYPE=dry-run; no wireless or privileged actions")
        return 0
    try:
        phys=list(Path("/sys/class/ieee80211").glob("phy*"))
        print("P2P_PHY_COUNT="+str(len(phys)))
        supported=False
        if len(phys)<=4:
            for phy in phys:
                if not re.fullmatch(r"phy[0-9]+",phy.name):continue
                r=subprocess.run(["/usr/sbin/iw","phy",phy.name,"info"],capture_output=True,text=True,timeout=3)
                if r.returncode==0 and re.search(r"(?m)^\s*\* P2P-client\s*$",r.stdout) and re.search(r"(?m)^\s*\* P2P-device\s*$",r.stdout):supported=True
        print("P2P_DRIVER_SUPPORT="+str(supported).lower())
        # Only fixed installed package metadata; no reads of credentials.
        root=Path("/usr/libexec/liquidsend-native-p2p")
        installed=False
        try:
            s=os.lstat(root)
            installed=stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
        except FileNotFoundError:pass
        print("P2P_PRIVILEGED_HELPER_INSTALLED="+str(installed).lower())
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"docs/ns-review"))
        from p2p_hardware_certification import certification_present
        print("P2P_INDEPENDENT_HARDWARE_CERTIFICATION="+str(certification_present()).lower())
        print("P2P_LIVE_ENTRY=blocked; reviewed privileged launcher and independent cleanup not installed")
        return 2
    except Exception:
        print("P2P_PREFLIGHT=blocked")
        return 2

if __name__=="__main__":raise SystemExit(main())
