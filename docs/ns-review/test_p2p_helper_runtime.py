"""Actual private root-helper wire in local fake service; no real root/NM."""
from contextlib import contextmanager
import ipaddress
import os
from pathlib import Path
import socket
import struct
import threading
import time
import unittest
from unittest.mock import patch
import p2p_helper_runtime as n
from p2p_helper_ipc import Channel,encode_obj

PREP=dict(device="/org/freedesktop/NetworkManager/Devices/3",base="fixture",index=3,local_mac="02:00:00:00:00:01")
JOIN=dict(ssid_hex=b"DIRECT-fixture".hex(),psk="fixture-only",offered_mac="02:00:00:00:00:03",
          ap_bssid="02:00:00:00:00:02",frequency=5180,port=123,allow_directed_scan=True,allow_gateway_candidate=True)

class Test(unittest.TestCase):
    def test_private_prepare_join_and_scoped_fd(self):
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        cli=Channel(parent);returned=[];events=[]
        @contextmanager
        def fixture(**kwargs):
            self.assertEqual(kwargs["psk"],b"fixture-only")
            self.assertTrue(kwargs["same_base_runtime_certified"])
            self.assertEqual(kwargs["base"],"fixture")
            events.append("join")
            def connect():
                a,b=socket.socketpair();b.close();return a
            connect.endpoint=("192.168.4.1",123);connect.guard=lambda:True
            try:yield connect
            finally:events.append("cleanup")
        with patch.object(n,"supervised_deadline",return_value=(Path("/run/fixture"),time.monotonic()+60)),             patch.object(n,"_source_gate",return_value=True),patch.object(n,"_local_uid",return_value=True),             patch.object(n,"_device_managed",return_value=True),patch.object(n,"verify_certificate",return_value=True),patch.object(n,"shared_released",return_value=True),             patch.object(n,"hardware_identity",return_value="a"*64),patch.object(n,"write_owner",return_value=None):
            t=threading.Thread(target=lambda:returned.append(n.serve(session_factory=fixture,_sock=child)))
            t.start()
            def exchange(data):
                cli.send(data);return cli.recv(time.monotonic()+3)
            try:
                self.assertEqual(exchange(b"P"+encode_obj(PREP))[0][:1],b"R")
                self.assertEqual(exchange(b"C"),(b"Y",None))
                raw,_=exchange(b"J"+encode_obj(JOIN));self.assertEqual(raw,b"L"+ipaddress.IPv4Address("192.168.4.1").packed+struct.pack("!H",123))
                self.assertEqual(exchange(b"V"),(b"Y",None))
                raw,fd=exchange(b"S");self.assertEqual(raw[:1],b"F");self.assertIsNotNone(fd);os.close(fd)
                self.assertEqual(exchange(b"Q"),(b"D",None))
            finally:cli.close();t.join(5)
        self.assertEqual(returned,[0]);self.assertEqual(events,["join","cleanup"])
    def test_cancel_before_join_never_calls_backend(self):
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET);cli=Channel(parent);returned=[]
        with patch.object(n,"supervised_deadline",return_value=(Path("/run/fixture"),time.monotonic()+60)),             patch.object(n,"_source_gate",return_value=True),patch.object(n,"_local_uid",return_value=True),             patch.object(n,"_device_managed",return_value=True),patch.object(n,"verify_certificate",return_value=True),patch.object(n,"hardware_identity",return_value="a"*64),patch.object(n,"write_owner",return_value=None):
            t=threading.Thread(target=lambda:returned.append(n.serve(session_factory=lambda **x:self.fail(),_sock=child)))
            t.start()
            cli.send(b"P"+encode_obj(PREP));self.assertEqual(cli.recv(time.monotonic()+3)[0][:1],b"R")
            cli.send(b"Q");t.join(5);cli.close()
        self.assertEqual(returned,[0])
    def test_mismatch_and_foreign_sender(self):
        parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET);cli=Channel(parent);returned=[]
        with patch.object(n,"supervised_deadline",return_value=(Path("/run/fixture"),time.monotonic()+60)),             patch.object(n,"_source_gate",return_value=True),patch.object(n,"_local_uid",return_value=True),             patch.object(n,"_device_managed",return_value=True),patch.object(n,"verify_certificate",return_value=True),patch.object(n,"shared_released",return_value=False),             patch.object(n,"hardware_identity",return_value="a"*64),patch.object(n,"write_owner",return_value=None):
            t=threading.Thread(target=lambda:returned.append(n.serve(session_factory=lambda **x:self.fail(),_sock=child)))
            t.start();cli.send(b"P"+encode_obj(PREP));cli.recv(time.monotonic()+3)
            cli.send(b"J"+encode_obj(JOIN));self.assertEqual(cli.recv(time.monotonic()+3),(b"E:SharedOwnershipNotReleased",None))
            t.join(5);cli.close()
        self.assertEqual(returned,[2])
