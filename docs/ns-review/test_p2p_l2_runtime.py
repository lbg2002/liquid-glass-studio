"""Private actual local seqpacket IPC with synthetic radio fixture only."""
from contextlib import contextmanager,ExitStack
from pathlib import Path
import socket
import threading
import time
import unittest
from unittest.mock import patch
from p2p_helper_ipc import Channel,encode_obj
from isolated_p2p_control import Peer
import p2p_l2_runtime as n
from p2p_l2_envelope import invitation,parse_invitation,seal,unseal,fingerprint
PREP=dict(device="/org/freedesktop/NetworkManager/Devices/3",base="fixture",index=3,local_mac="02:00:00:00:00:01")
PEER=Peer(b"DIRECT-Ab-fixture",b"synthetic-only-psk","02:00:00:00:00:02","02:00:00:00:00:03",2412)

def prepare(role,approved=True):
    return b"M"+encode_obj({"role":role,"prepare":PREP,"measurement_only":True,"user_approved_risk":approved})
class Tests(unittest.TestCase):
    def setup_wire(self,stack,session):
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        child.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        ch=Channel(parent);ret=[]
        mocks={"supervised_deadline":(Path("/run/fixture"),time.monotonic()+55),"_source_gate":True,
               "wired_carrier":True,"base_detached":True,"_local_uid":True,"_device_managed":True,
               "hardware_identity":"a"*64,"write_owner":None,"shared_released":True}
        for k,v in mocks.items():stack.enter_context(patch.object(n,k,return_value=v))
        t=threading.Thread(target=lambda:ret.append(n.serve_measurement(_sock=child,session_factory=session)))
        t.start()
        def exchange(data):
            ch.send(data)
            reply=ch.recv(time.monotonic()+3)
            if reply==(b"D",None):ch.send(b"X")
            return reply
        stack.callback(lambda:t.join(5));stack.callback(ch.close)
        return exchange,ret,t
    def test_client_only_l2_no_socket_path_and_cleanup(self):
        events=[]
        @contextmanager
        def session(**kw):
            self.assertEqual(kw["role"],"client");self.assertEqual(kw["peer"].psk,PEER.psk)
            self.assertTrue(kw["observer_ready"]());events.append("joined")
            from p2p_l2_measurement import L2
            try:yield L2(lambda:True)
            finally:events.append("cleaned")
        with ExitStack() as stack:
            x,r,t=self.setup_wire(stack,session)
            self.assertEqual(x(prepare("client"))[0][:1],b"R")
            self.assertEqual(x(b"C"),(b"Y",None))
            self.assertEqual(x(b"J"+n.peer_wire(PEER)),(b"O",None))
            self.assertEqual(x(b"A"),(b"L",None))
            self.assertEqual(x(b"V"),(b"Y",None))
            self.assertEqual(x(b"S"),(b"E:InvalidCommand",None))
            t.join(3);self.assertEqual(r,[2]);self.assertEqual(events,["joined","cleaned"])
    def test_go_fixture_private_only_and_cancel(self):
        @contextmanager
        def sess(**kw):
            self.assertEqual(kw["peer"],"02:00:00:00:00:04");self.assertTrue(kw["observer_ready"]())
            from p2p_l2_measurement import L2
            yield L2(lambda:True,PEER,lambda:True)
        with ExitStack() as stack:
            x,r,t=self.setup_wire(stack,sess)
            self.assertEqual(x(prepare("GO"))[0][:1],b"R")
            self.assertEqual(x(b"C"),(b"Y",None))
            self.assertEqual(x(b"G02:00:00:00:00:04"),(b"O",None))
            data,fd=x(b"A");self.assertIsNone(fd);self.assertEqual(data[:1],b"T")
            self.assertEqual(n.peer_from_wire(data[1:]),PEER)
            self.assertEqual(x(b"W"),(b"Y",None))
            self.assertEqual(x(b"Q"),(b"D",None))
            t.join(3);self.assertEqual(r,[0])
    def test_refuse_no_explicit_risk(self):
        with ExitStack() as stack:
            x,r,t=self.setup_wire(stack,lambda **k:self.fail())
            self.assertEqual(x(prepare("GO",False)),(b"E:CalibrationUnarmed",None))
            t.join(3);self.assertEqual(r,[2])
    def test_envelope_only_owner_key_decrypts_and_tamper_rejected(self):
        key,token=invitation(PREP["local_mac"])
        self.assertEqual(parse_invitation(token)[2],PREP["local_mac"])
        response=seal(token,PEER)
        self.assertNotIn(PEER.psk.decode(),response)
        self.assertEqual(unseal(key,token,response),PEER)
        self.assertEqual(len(fingerprint(response)),16)
        other,wrong=invitation("02:00:00:00:00:04")
        with self.assertRaises(Exception):unseal(other,wrong,response)
        from p2p_l2_envelope import decode,encode
        raw=bytearray(decode(response));raw[-1]^=1
        with self.assertRaises(Exception):unseal(key,token,encode(bytes(raw)))

class OwnershipTests(unittest.TestCase):
    def test_cable_loss_stops_runtime_not_cleanup(self):
        import p2p_l2_measurement as m
        with patch.object(m,"base_detached",return_value=True),patch.object(m,"shared_released",return_value=True),patch.object(m,"wired_identity",return_value=("fixture",5)) as wired:
            cleanup,active=m.measurement_ownership("fixture","base",7,"02:00:00:00:00:01",("fixture",5))
            self.assertTrue(cleanup());self.assertTrue(active())
            wired.return_value=None
            self.assertTrue(cleanup());self.assertFalse(active())
        with patch.object(m,"base_detached",return_value=False),patch.object(m,"shared_released",return_value=True):
            cleanup,active=m.measurement_ownership("fixture","base",7,"02:00:00:00:00:01",("fixture",5))
            self.assertFalse(cleanup());self.assertFalse(active())

class UnwiredRoleTests(unittest.TestCase):
    def test_explicit_unwired_is_go_only(self):
        d={"role":"GO","measurement_only":True,"user_approved_risk":True,"unwired_go":True,"prepare":PREP}
        self.assertEqual(n.parse_role(encode_obj(d))[2],True)
        d["role"]="client"
        with self.assertRaises(Exception):n.parse_role(encode_obj(d))
        d["unwired_go"]=False
        self.assertEqual(n.parse_role(encode_obj(d))[2],False)
    def test_lost_local_seat_stops_not_cleanup(self):
        import p2p_l2_measurement as m
        status=[True]
        with patch.object(m,"base_detached",return_value=True),patch.object(m,"shared_released",return_value=True):
            cleanup,active=m.measurement_ownership("fixture","base",7,"02:00:00:00:00:01",None,lambda:status[0])
            self.assertTrue(cleanup());self.assertTrue(active())
            status[0]=False
            self.assertTrue(cleanup());self.assertFalse(active())
    def test_exact_pid_logind_not_another_active_session(self):
        import p2p_local_seat as s
        from types import SimpleNamespace
        row={"User":(123,"/user"),"Seat":("seat0","/seat"),"Active":True,"Remote":False,
            "State":"active","Class":"user","Type":"wayland"}
        with patch.object(s,"system_bus",return_value=(None,None,SimpleNamespace(Variant=lambda sig,values:values))),patch.object(s,"root_owner",return_value=":1.99"),patch.object(s,"dbus_call",return_value=("/org/freedesktop/login1/session/test",)) as call,patch.object(s,"prop",side_effect=lambda *args:row[args[-1]]):
            self.assertTrue(s.local_seat(42,123));self.assertEqual(call.call_args.args[-1],(42,))
            row["Remote"]=True;self.assertFalse(s.local_seat(42,123));row["Remote"]=False
            row["User"]=(124,"/user");self.assertFalse(s.local_seat(42,123));row["User"]=(123,"/user")
            row["Active"]=False;self.assertFalse(s.local_seat(42,123))
        with patch.object(s,"system_bus",side_effect=RuntimeError):self.assertFalse(s.local_seat(42,123))

class UnwiredWireTests(Tests):
    def test_no_wire_go_requires_own_active_seat_and_no_client_fallback(self):
        @contextmanager
        def sess(**kw):
            self.assertTrue(kw["allow_unwired_go"]);self.assertEqual(kw["role"],"GO")
            self.assertTrue(kw["local_control"]());self.assertTrue(kw["observer_ready"]())
            from p2p_l2_measurement import L2
            yield L2(lambda:True,PEER,lambda:True)
        d={"role":"GO","prepare":PREP,"measurement_only":True,"user_approved_risk":True,"unwired_go":True}
        with ExitStack() as stack:
            x,r,t=self.setup_wire(stack,sess)
            stack.enter_context(patch.object(n,"wired_carrier",return_value=False))
            stack.enter_context(patch.object(n,"local_seat",return_value=True))
            self.assertEqual(x(b"M"+encode_obj(d))[0][:1],b"R")
            self.assertEqual(x(b"C"),(b"Y",None))
            self.assertEqual(x(b"G02:00:00:00:00:04"),(b"O",None))
            self.assertEqual(x(b"A")[0][:1],b"T")
            self.assertEqual(x(b"Q"),(b"D",None))
            t.join(3);self.assertEqual(r,[0])
        with ExitStack() as stack:
            x,r,t=self.setup_wire(stack,lambda **kw:self.fail())
            stack.enter_context(patch.object(n,"wired_carrier",return_value=False))
            stack.enter_context(patch.object(n,"local_seat",return_value=False))
            self.assertEqual(x(b"M"+encode_obj(d)),(b"E:LocalOwnerRequired",None))
            t.join(3);self.assertEqual(r,[2])
        with ExitStack() as stack:
            x,r,t=self.setup_wire(stack,lambda **kw:self.fail())
            stack.enter_context(patch.object(n,"wired_carrier",return_value=False))
            self.assertEqual(x(prepare("client")),(b"E:CalibrationWiredRequired",None))
            t.join(3);self.assertEqual(r,[2])
