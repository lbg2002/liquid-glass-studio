import struct
import unittest
from p2p_calibration_netlink import *
def msg(kind,body=b"",pid=0,seq=0):
    n=HEADER.size+len(body)
    return HEADER.pack(n,kind,0,seq,pid)+body+b"\0"*(align(n)-n)
def link(index=4,name=b"fixture",kind=NEWLINK):
    data=name+b"\0";n=4+len(data)
    return msg(kind,IFINFO.pack(0,0,1,index,0,0)+struct.pack("=HH",n,3)+data+b"\0"*(align(n)-n))
class Tests(unittest.TestCase):
    def test_exact_base_event(self):
        s=Observations(4,b"fixture")
        self.assertTrue(consume(link(),s));self.assertTrue(s.clean())
    def test_transient_new_then_deleted_is_failure(self):
        s=Observations(4,b"fixture")
        self.assertFalse(consume(link(8,b"unexpected")+link(8,b"unexpected",DELLINK),s))
        self.assertTrue(s.new_data_link)
    def test_original_link_rename_or_delete(self):
        for raw in (link(name=b"other"),link(kind=DELLINK)):
            s=Observations(4,b"fixture");self.assertFalse(consume(raw,s));self.assertTrue(s.original_link_lost)
    def test_loss_and_wrong_sender(self):
        for raw in (msg(NLMSG_OVERRUN),msg(NLMSG_ERROR),msg(NEWLINK,b"x"),b"x",msg(NEWROUTE,pid=9)):
            s=Observations(4,b"fixture");self.assertFalse(consume(raw,s));self.assertTrue(s.lost)
        for kwargs in ({"kernel_sender":False},{"truncated":True}):
            s=Observations(4,b"fixture");self.assertFalse(consume(link(),s,**kwargs));self.assertTrue(s.lost)
    def test_address_route_fail(self):
        for typ,key in ((NEWADDR,"unexpected_address"),(DELADDR,"unexpected_address"),(NEWROUTE,"unexpected_route"),(DELROUTE,"unexpected_route")):
            s=Observations(4,b"fixture");self.assertFalse(consume(msg(typ),s));self.assertTrue(getattr(s,key))
    def test_observer_unarmed_no_socket(self):
        with self.assertRaises(RuntimeError):
            Observer(Observations(4,b"fixture"),armed=False,isolated_owner=lambda:True,deadline=0,socket_factory=lambda *a: self.fail())

    def test_existing_link_update_and_base_master(self):
        state=Observations(4,b"fixture",existing={8:b"wired"})
        self.assertTrue(consume(link(8,b"wired"),state))
        body=IFINFO.pack(0,0,1,4,0,0)
        name=b"fixture\0";size=4+len(name)
        body+=struct.pack("=HH",size,3)+name+b"\0"*(align(size)-size)
        body+=struct.pack("=HHI",8,10,8)
        self.assertFalse(consume(msg(NEWLINK,body),state))
        self.assertTrue(state.original_link_lost)

    def test_finish_drains_idle_and_late_link_without_timeout_polling(self):
        from unittest.mock import Mock
        for events,ok in [([],True),([link(7,b"extra")],False)]:
            sock=Mock()
            queue=list(events)
            def receive(*args):
                sock.setblocking.assert_called_once_with(False)
                if not queue:raise BlockingIOError()
                return queue.pop(),[],0,(0,0)
            sock.recvmsg.side_effect=receive
            observer=Observer(Observations(4,b"fixture"),armed=True,
                isolated_owner=lambda:True,deadline=time.monotonic()+10,
                socket_factory=lambda *args:sock)
            observer._thread=Mock()
            observer._thread.is_alive.return_value=False
            self.assertIs(observer.finish(),ok)
            sock.close.assert_called_once()
