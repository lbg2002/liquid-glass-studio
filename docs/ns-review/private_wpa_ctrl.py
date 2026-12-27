"""Owned wpa_supplicant AF_UNIX control transport; import inert.
Never discovers shared control sockets or runs commands. Caller must supply
separately verified dedicated daemon/socket identity and live exclusive lease.
Only synthetic private socket tests accompany this transport.
"""
import os
import re
import secrets
import socket
import stat
import struct
import time
from pathlib import Path

MAX_MESSAGE=65535
MAX_REQUEST=4096
class ControlError(Exception):
    """Fixed categories only; never include command/event/reply text."""
    pass

def need(ok,code):
    if not ok:raise ControlError(code)

def identity(path,uid,kind):
    try:s=os.lstat(path)
    except OSError:raise ControlError("ControlPathUnavailable") from None
    need(s.st_uid==uid and kind(s.st_mode) and not (s.st_mode&0o022),"ControlPathUnsafe")
    return (s.st_dev,s.st_ino)

def directory(path,uid):
    # Dedicated exact directory: real owner should be root 0700, test
    # owner may be current uid. Never accept symlinks anywhere in the path.
    path=Path(path)
    need(path.is_absolute() and path==Path(os.path.normpath(str(path))),"ControlPathUnsafe")
    for prefix in [path,*path.parents]:
        try:s=os.lstat(prefix)
        except OSError:raise ControlError("ControlPathUnavailable") from None
        need(stat.S_ISDIR(s.st_mode),"ControlPathUnsafe")
        if prefix==path:
            need(s.st_uid==uid and stat.S_IMODE(s.st_mode)==0o700,"ControlPathUnsafe")
        elif s.st_mode&0o022:
            # /tmp-like sticky parents allowed only when the secure child
            # directory is itself verified and cannot be replaced by others.
            need(bool(s.st_mode&stat.S_ISVTX) and s.st_uid==0,"ControlPathUnsafe")
    return identity(path,uid,stat.S_ISDIR)

class Channel:
    def __init__(self,server,client_dir,uid,pid,lease):
        self.server=server;self.client_dir=client_dir
        self.uid=uid;self.pid=pid;self.lease=lease
        self.target_id=identity(server,uid,stat.S_ISSOCK)
        self.dir_id=directory(client_dir,uid)
        self.path=None;self.local_id=None;self.sock=None
        self.cleanup_ok=True
        try:
            self.check()
            self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
            self.sock.set_inheritable(False)
            self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            # Dedicated private owner-only directory, token never derived
            # from a peer address or credentials; no secret file content.
            self.path=client_dir/("c-"+secrets.token_hex(8))
            need(len(os.fsencode(self.path))<108 and len(os.fsencode(server))<108,"ControlPathTooLong")
            self.sock.bind(str(self.path))
            # Capture exact inode immediately so even chmod failure cleans up
            # only this new owner socket. Private parent already excludes others.
            st=os.lstat(self.path)
            need(st.st_uid==uid and stat.S_ISSOCK(st.st_mode),"ControlPathUnsafe")
            self.local_id=(st.st_dev,st.st_ino)
            os.chmod(self.path,0o600,follow_symlinks=False)
            need(identity(self.path,uid,stat.S_ISSOCK)==self.local_id,"ControlSocketReplaced")
            self.sock.connect(str(server))
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        need(self.lease.valid(),"ExclusiveLeaseLost")
        need(identity(self.server,self.uid,stat.S_ISSOCK)==self.target_id,"ControlSocketReplaced")
        need(directory(self.client_dir,self.uid)==self.dir_id,"ControlDirectoryReplaced")

    def send(self,command,deadline):
        self.check()
        need(type(command) is bytes and 0<len(command)<=MAX_REQUEST and not any(x in command for x in (b"\0",b"\r",b"\n")),"ControlCommandInvalid")
        remaining=deadline-time.monotonic();need(remaining>0,"ControlTimeout")
        self.sock.settimeout(min(remaining,2))
        try:
            need(self.sock.send(command)==len(command),"ControlSendFailed")
        except (OSError,TimeoutError):raise ControlError("ControlSendFailed") from None

    def recv(self,deadline,*,allow_empty=False):
        self.check()
        remaining=deadline-time.monotonic();need(remaining>0,"ControlTimeout")
        self.sock.settimeout(remaining)
        try:
            data,anc,flags,_=self.sock.recvmsg(MAX_MESSAGE,socket.CMSG_SPACE(struct.calcsize("3i"))+socket.CMSG_SPACE(16*struct.calcsize("i")),socket.MSG_CMSG_CLOEXEC)
        except TimeoutError:raise ControlError("ControlTimeout") from None
        except OSError:raise ControlError("ControlReceiveFailed") from None
        import array
        unexpected=False
        for level,kind,value in anc:
            if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                items=array.array("i");items.frombytes(value[:len(value)//items.itemsize*items.itemsize])
                for fd in items:os.close(fd)
                unexpected=True
        need(not unexpected and not flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) and (allow_empty or bool(data)),"ControlReplyInvalid")
        creds=[x for level,kind,x in anc if level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS]
        need(len(creds)==1 and len(creds[0])==struct.calcsize("3i"),"ControlCredentialsMissing")
        sender_pid,sender_uid,_=struct.unpack("3i",creds[0])
        need(sender_pid==self.pid and sender_uid==self.uid,"ControlPeerMismatch")
        self.check()
        return data

    def request(self,command,deadline):
        self.send(command,deadline)
        # Stock 2.11 sends a credential-bearing zero-length datagram for
        # a cache miss, empty station list, or end of that list. Never
        # treat an empty event, ACK, timeout or foreign packet as a reply.
        empty = command == b"STA-FIRST" or re.fullmatch(
            rb"(?:BSS|STA-NEXT) (?:[0-9a-f]{2}:){5}[0-9a-f]{2}", command
        ) is not None
        return self.recv(deadline,allow_empty=empty)

    def close(self):
        if self.sock is not None:
            self.sock.close();self.sock=None
        if self.path is not None and self.local_id is not None:
            try:
                st=os.lstat(self.path)
                if st.st_uid==self.uid and stat.S_ISSOCK(st.st_mode) and (st.st_dev,st.st_ino)==self.local_id:
                    os.unlink(self.path)
                else:self.cleanup_ok=False
            except FileNotFoundError:pass
            except OSError:self.cleanup_ok=False
        self.path=None;self.local_id=None
        return self.cleanup_ok

class PrivateWpaControl:
    """Separate request and ATTACH event channels. No global system access.
    Root helper supplies exact owned server path and PID/UID verified out of
    band by its process/interface lease.
    """
    def __init__(self,*,armed,server_path,client_dir,expected_pid,lease,expected_uid=0):
        self.requests=None;self.events=None;self.attached=False;self.cleanup_ok=True
        need(armed is True and lease.valid() and type(expected_pid) is int and expected_pid>0,"ExclusiveLeaseRequired")
        need(type(expected_uid) is int and expected_uid==os.geteuid(),"ControlOwnerMismatch")
        server=Path(server_path);clients=Path(client_dir)
        need(server.is_absolute() and re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",server.name),"ControlPathUnsafe")
        directory(server.parent,expected_uid);directory(clients,expected_uid)
        try:
            self.requests=Channel(server,clients,expected_uid,expected_pid,lease)
            self.events=Channel(server,clients,expected_uid,expected_pid,lease)
            self._attach()
        except BaseException:
            self.close()
            raise

    @staticmethod
    def is_event(raw):
        # Prefix only; never log event text (some group events contain
        # temporary credentials). Caller parses exact allowlisted fields.
        return bool(re.match(rb"^(?:IFNAME=[A-Za-z0-9_.-]{1,15} )?<\d{1,2}>",raw))

    def _attach(self):
        deadline=time.monotonic()+2
        self.events.send(b"ATTACH",deadline)
        for _ in range(16):
            reply=self.events.recv(deadline)
            if reply==b"OK\n":
                self.attached=True
                return
            need(self.is_event(reply),"ControlAttachFailed")
        raise ControlError("ControlAttachFailed")

    def request(self,command):
        need(self.requests is not None,"ControlClosed")
        # Request path never accepts an unsolicited event as a response.
        out=self.requests.request(command,time.monotonic()+2)
        need(not self.is_event(out),"ControlUnexpectedEvent")
        return out

    def event(self,deadline):
        need(self.attached and self.events is not None and time.monotonic()<deadline<=time.monotonic()+60,"ControlEventDeadlineInvalid")
        out=self.events.recv(deadline)
        need(self.is_event(out),"ControlUnexpectedReply")
        return out

    def close(self):
        if self.events is not None:
            if self.attached:
                try:self.events.request(b"DETACH",time.monotonic()+1)
                except ControlError:pass
            self.cleanup_ok=self.events.close() and self.cleanup_ok;self.events=None
        if self.requests is not None:
            self.cleanup_ok=self.requests.close() and self.cleanup_ok;self.requests=None
        self.attached=False
        return self.cleanup_ok
    def __enter__(self):return self
    def __exit__(self,*_):self.close();return False
