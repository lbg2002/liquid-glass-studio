"""Per-process only: no global coredump/sysctl changes."""
import ctypes
import resource
from pathlib import Path

def protect_current_process():
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    # Inherited across exec (unlike PR_SET_DUMPABLE). Only this process
    # and its children; never touch kernel-wide coredump settings.
    path=Path("/proc/self/coredump_filter")
    try:
        path.write_text("0")
        if int(path.read_text().strip(),16)!=0:return False
    except (OSError,ValueError):return False
    libc=ctypes.CDLL(None,use_errno=True)
    # PR_SET_DUMPABLE=4; Linux. Does not promise zeroization of immutable
    # Python/GVariant/daemon memory copies or prevent privileged root access.
    return libc.prctl(4,0,0,0,0)==0
