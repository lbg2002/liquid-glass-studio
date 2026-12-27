"""Remove only exact, root-owned ephemeral session metadata after fully
verified cleanup. On failure preserve private /run recovery data.
"""
from pathlib import Path
import os
import errno
import re
import stat
from helper_cleanup import _dir_fd

PLAN_NAMES={"owned-base-plan.json","owned-ip-plan.json","owned-ipv6-plan.json","owned-l2-ipv4-plan.json"}

def remove_verified(directory,base=None,*,armed=False,_uid=0,_run_root=Path("/run")):
    if armed is not True:return False
    try:
        root=Path(directory);fd=_dir_fd(root,uid=_uid,run_root=_run_root)
        try:
            contents=set(os.listdir(fd))
            if not contents.issubset(PLAN_NAMES|{"ctrl","clients"}):return False
            for name in contents&PLAN_NAMES:
                s=os.stat(name,dir_fd=fd,follow_symlinks=False)
                if not(stat.S_ISREG(s.st_mode) and s.st_uid==_uid and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1):return False
            for name in contents&{"ctrl","clients"}:
                d=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                try:
                    s=os.fstat(d)
                    if s.st_uid!=_uid or stat.S_IMODE(s.st_mode)!=0o700:return False
                    entries=os.listdir(d)
                    for child in entries:
                        allowed=(base is not None and child in (base,("p2p-dev-"+base)[:15])) if name=="ctrl" else bool(re.fullmatch(r"c-[0-9a-f]{16}",child))
                        st=os.stat(child,dir_fd=d,follow_symlinks=False)
                        if not(allowed and stat.S_ISSOCK(st.st_mode) and st.st_uid==_uid and st.st_nlink==1):return False
                    # Only daemon-owned stale sockets after independently
                    # verified daemon and group cleanup, no arbitrary files.
                    for child in entries:os.unlink(child,dir_fd=d)
                finally:os.close(d)
                os.rmdir(name,dir_fd=fd)
            for name in contents&PLAN_NAMES:os.unlink(name,dir_fd=fd)
            os.fsync(fd)
        finally:os.close(fd)
        # RuntimeDirectory can be a systemd read-write bind mount inside
        # ProtectSystem=strict. With Preserve=yes it may remain as an empty
        # root0700 directory; no secrets or ownership metadata remain.
        try:root.rmdir()
        except OSError as exc:
            if exc.errno!=errno.EBUSY or any(root.iterdir()):return False
        return True
    except Exception:return False
