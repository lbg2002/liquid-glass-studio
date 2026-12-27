"""Strict logind PID-bound local-seat proof for explicit unwired GO only."""
import os
from private_supplicant_owner import system_bus,root_owner,dbus_call,prop

def local_seat(pid,uid):
    if type(pid) is not int or pid<=1 or type(uid) is not int or uid<=0:return False
    try:
        b,g,v=system_bus()
        name="org.freedesktop.login1";owner=root_owner(b,g,v,name)
        p,=dbus_call(b,g,v,owner,"/org/freedesktop/login1",name+".Manager","GetSessionByPID",v.Variant("(u)",(pid,)))
        if not isinstance(p,str) or not p.startswith("/org/freedesktop/login1/session/"):return False
        q=lambda k:prop(b,g,v,owner,p,name+".Session",k)
        user=q("User");seat=q("Seat")
        return (type(user) in (tuple,list) and len(user)==2 and user[0]==uid and
                type(seat) in (tuple,list) and len(seat)==2 and seat[0]=="seat0" and
                q("Active") is True and q("Remote") is False and q("State")=="active" and
                q("Class")=="user" and q("Type") in ("wayland","x11","tty"))
    except Exception:return False

def local_terminal():
    # Exact calling process, not merely some active session of same UID.
    return (os.isatty(0) and os.isatty(1) and
            not any(os.environ.get(k) for k in ("SSH_CLIENT","SSH_CONNECTION","SSH_TTY")) and
            local_seat(os.getpid(),os.getuid()))
