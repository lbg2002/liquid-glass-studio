"""Native direct-child download association; not a file operation capability."""
import hashlib
import hmac
import os
import re
import stat

HEX32=re.compile(r"[a-f0-9]{32}\Z")
HEX64=re.compile(r"[a-f0-9]{64}\Z")

def _canonical(value):
    if not isinstance(value,str) or not value.startswith("/") or len(value)>4096:
        return False
    try:
        raw=value.encode("utf-8","strict")
    except UnicodeError:
        return False
    return len(raw)<=4096 and not any(ord(c)<32 or ord(c)==127 for c in value) and all(p and p not in (".","..") for p in value.split("/")[1:])

def match_key(key,session):
    if not isinstance(key,str) or not HEX64.fullmatch(key) or not isinstance(session,str) or not HEX32.fullmatch(session):
        raise ValueError("Invalid match identity")
    return hmac.new(bytes.fromhex(key),("LB1-match|"+session).encode(),hashlib.sha256).hexdigest()

def match_tag(key,root,path):
    """Reject unknown mapping, symlinks, nested paths and special files.
    May mark a not-yet-created direct child; actual observer evidence remains
    necessary for any association. No file contents or file descriptor returned.
    """
    if not isinstance(key,str) or not HEX64.fullmatch(key) or not _canonical(root) or not _canonical(path):
        return None
    if os.path.dirname(path)!=root:
        return None
    try:
        if os.path.realpath(root,strict=True)!=root or not stat.S_ISDIR(os.lstat(root).st_mode):
            return None
        try:
            info=os.lstat(path)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(info.st_mode):return None
    except (OSError,ValueError):
        return None
    return hmac.new(bytes.fromhex(key),path.encode("utf-8"),hashlib.sha256).hexdigest()
