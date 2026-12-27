"""Read-only isolated-L2 netlink observer.

Run from a distinct, supervised observer process in the already-owned test
network namespace, subscribed before group creation. It receives kernel
control-plane metadata only, not packet content. No netlink request to change
anything, no raw event output. No use in production host namespace: unrelated
link/address/route events there deliberately invalidate this L2 scope.
"""
import socket
import struct
import threading
import time
from dataclasses import dataclass,field

# Linux uapi rtnetlink.h multicast bitmasks and message constants.
GROUPS=1|0x10|0x40|0x100|0x400 # LINK, IPv4/IPv6 IFADDR and ROUTE
NLMSG_ERROR=2;NLMSG_OVERRUN=4
NEWLINK=16;DELLINK=17;NEWADDR=20;DELADDR=21;NEWROUTE=24;DELROUTE=25
HEADER=struct.Struct("=IHHII");IFINFO=struct.Struct("=BBHiII")
MAX_DATAGRAM=64*1024
def align(n):return (n+3)&~3

@dataclass
class Observations:
    base_index:int
    base_name:bytes
    existing:dict=field(default_factory=dict,repr=False)
    _lock:object=field(default_factory=threading.Lock,repr=False)
    lost:bool=False
    new_data_link:bool=False
    original_link_lost:bool=False
    unexpected_address:bool=False
    unexpected_route:bool=False
    def mark(self,key):
        with self._lock:setattr(self,key,True)
    def clean(self):
        with self._lock:
            return not any((self.lost,self.new_data_link,self.original_link_lost,self.unexpected_address,self.unexpected_route))

def consume(data,state,*,kernel_sender=True,truncated=False):
    if not kernel_sender or truncated or type(data) is not bytes or not 0<len(data)<=MAX_DATAGRAM:
        state.mark("lost");return False
    i=0
    while i<len(data):
        if len(data)-i<HEADER.size:state.mark("lost");break
        length,kind,flags,seq,pid=HEADER.unpack_from(data,i)
        if length<HEADER.size or i+length>len(data) or i+align(length)>len(data):
            state.mark("lost");break
        body=data[i+HEADER.size:i+length];i+=align(length)
        # Only multicast notifications from kernel (no requested dumps).
        if pid!=0 or seq!=0 or flags&0x10 or kind in (NLMSG_ERROR,NLMSG_OVERRUN):
            state.mark("lost");continue
        if kind in (NEWLINK,DELLINK):
            if len(body)<IFINFO.size:state.mark("lost");continue
            _,_,_,index,_,_=IFINFO.unpack_from(body)
            expected=state.base_name if index==state.base_index else state.existing.get(index)
            if expected is None:
                # Any newly appearing link fails, even if immediately gone.
                state.mark("new_data_link");continue
            if kind==DELLINK:state.mark("original_link_lost");continue
            # Kernel IFLA_IFNAME (3). Existing unrelated link state updates
            # are not new data links, but rename/delete still invalidates.
            p=IFINFO.size;names=[]
            while p<len(body):
                if p+4>len(body):state.mark("lost");break
                size,tag=struct.unpack_from("=HH",body,p)
                if size<4 or p+align(size)>len(body):state.mark("lost");break
                kind_attr=tag&0x3fff
                if kind_attr==3:names.append(body[p+4:p+size])
                if index==state.base_index and kind_attr==10:
                    # IFLA_MASTER: no bridge/bond/team/VRF attachment on
                    # measured base, no accidental L2 forwarding.
                    if size!=8 or struct.unpack_from("=I",body,p+4)[0]!=0:
                        state.mark("original_link_lost")
                p+=align(size)
            if names!=[expected+b"\0"]:state.mark("original_link_lost")
        elif kind in (NEWADDR,DELADDR):
            # No addresses may be configured or removed during isolated L2
            # measurement; RA/SLAAC and DHCP likewise fail.
            state.mark("unexpected_address")
        elif kind in (NEWROUTE,DELROUTE):
            state.mark("unexpected_route")
        else:
            # Unknown messages in precisely subscribed groups are not proof.
            state.mark("lost")
    return state.clean()

class Observer:
    def __init__(self,state,*,armed=False,isolated_owner,deadline,socket_factory=socket.socket,host_measurement=False):
        if not (armed is True and isolated_owner() is True and time.monotonic()<deadline<=time.monotonic()+150):
            raise RuntimeError("CalibrationObserverUnarmed")
        self.state,self.guard,self.deadline=state,isolated_owner,deadline
        self.sock=socket_factory(socket.AF_NETLINK,socket.SOCK_RAW,socket.NETLINK_ROUTE)
        self.sock.set_inheritable(False)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,1024*1024)
            # Never set NETLINK_NO_ENOBUFS: loss must be observable.
            self.sock.bind((0,GROUPS))
            if host_measurement is True:
                # Subscribe first, then snapshot established links before
                # coordinator starts any experiment group. No new addresses
                # or routes accepted; all other data-link changes reported.
                state.existing={i:n.encode("ascii") for i,n in socket.if_nameindex() if i!=state.base_index}
            self.sock.settimeout(.25)
        except Exception:self.sock.close();raise
        self._stop=threading.Event()
        self._thread=None
    def start(self):
        if self._thread is not None:raise RuntimeError("CalibrationObserverAlreadyStarted")
        self._thread=threading.Thread(target=self._run,daemon=False);self._thread.start()
    def _run(self):
        try:
            while not self._stop.is_set():
                if time.monotonic()>=self.deadline or self.guard() is not True:
                    self.state.mark("lost");return
                try:data,anc,flags,peer=self.sock.recvmsg(MAX_DATAGRAM,0)
                except socket.timeout:continue
                except OSError:self.state.mark("lost");return
                consume(data,self.state,kernel_sender=(type(peer) is tuple and peer[0]==0),
                        truncated=bool(flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) or anc))
        except BaseException:self.state.mark("lost")
    def finish(self):
        # Stop only after independent measurement coordinator's final
        # snapshot and before returning PHY to its prior namespace. A lost
        # observer or thread that does not join invalidates the evidence.
        self._stop.set()
        if self._thread is None:self.state.mark("lost")
        else:
            self._thread.join(.5)
            if self._thread.is_alive():self.state.mark("lost")
        # Drain queued notifications after the worker stops. Do not discard
        # events racing the final snapshot; bounded overflow/unknown means
        # false. Coordinator must keep exclusive ownership until this ACK.
        if self._thread is not None and not self._thread.is_alive():
            # Explicit nonblocking mode also disables Python timeout polling
            # during the drain. An idle queue ends with EAGAIN, not loss.
            try:self.sock.setblocking(False)
            except OSError:
                self.state.mark("lost")
                self.sock.close()
                return False
            for _ in range(128):
                try:data,anc,flags,peer=self.sock.recvmsg(MAX_DATAGRAM,0,socket.MSG_DONTWAIT)
                except BlockingIOError:break
                except OSError:self.state.mark("lost");break
                consume(data,self.state,kernel_sender=(type(peer) is tuple and peer[0]==0),
                        truncated=bool(flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC) or anc))
            else:self.state.mark("lost")
        self.sock.close()
        return self.state.clean()
