#!/usr/bin/python3 -I
"""Installed single-use root helper entry; developer checkout cannot run it.

Must be launched by the separately authorized bounded transient systemd unit,
not sudo from arbitrary user paths. Root package/hash check before imports.
"""
import os
from pathlib import Path
import stat
import sys

ROOT=Path("/usr/libexec/liquidsend-native-p2p")

def _trusted_launcher():
    if os.geteuid()!=0 or Path(__file__)!=ROOT/"helper.py":return False
    for p in (ROOT/"helper.py",ROOT/"privileged_install_guard.py",ROOT,*ROOT.parents):
        try:
            s=os.lstat(p)
            if s.st_uid!=0 or s.st_mode&0o022:return False
            if p.name.endswith(".py"):
                if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:return False
            elif not stat.S_ISDIR(s.st_mode):return False
        except OSError:return False
    return True


def main():
    if sys.argv[1:] not in (["--serve"],["--cleanup"],["--measure-l2"]) or not _trusted_launcher():return 2
    # Immutable root-owned installation tree only; -I excludes user site.
    sys.path.insert(0,str(ROOT))
    from privileged_install_guard import verify_install
    if not verify_install():return 2
    if sys.argv[1]=="--measure-l2":
        from p2p_l2_runtime import serve_measurement
        return serve_measurement()
    from p2p_helper_runtime import serve,cleanup
    return serve() if sys.argv[1]=="--serve" else cleanup()

if __name__=="__main__":
    try:raise SystemExit(main())
    except (Exception,KeyboardInterrupt):raise SystemExit(2)
