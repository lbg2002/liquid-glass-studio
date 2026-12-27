"""Synthetic AF_UNIX packets only; no real wpa_supplicant or wireless."""
import importlib.util
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
s=importlib.util.spec_from_file_location("ctrl",Path(__file__).with_name("private_wpa_ctrl.py"))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Lease:
    def __init__(self):self.alive=True
    def valid(self):return self.alive
class Mock:
    def __init__(self,path):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        self.sock.bind(str(path));os.chmod(path,0o600)
        self.sock.settimeout(.1)
        self.path=path
        self.stop=threading.Event();self.thread=threading.Thread(target=self.run,daemon=True)
        self.event_path=None;self.command_path=None;self.errors=[]
        self.thread.start()
    def run(self):
        while not self.stop.is_set():
            try:msg,peer=self.sock.recvfrom(4096)
            except TimeoutError:continue
            except OSError:return
            try:
                if msg==b"ATTACH":
                    self.event_path=peer
                    self.sock.sendto(b"OK\n",peer)
                elif msg==b"DETACH":
                    if peer!=self.event_path:self.errors.append("WrongChannel")
                    self.sock.sendto(b"OK\n",peer)
                elif msg==b"PING":
                    self.command_path=peer
                    self.sock.sendto(b"PONG\n",peer)
                    if self.event_path:self.sock.sendto(b"<3>P2P-GROUP-STARTED fixture client",self.event_path)
                else:self.sock.sendto(b"FAIL\n",peer)
            except OSError:pass
    def close(self):
        self.stop.set();self.thread.join(1);self.sock.close()
        try:self.path.unlink()
        except FileNotFoundError:pass
class WireTests(unittest.TestCase):
    def test_dual_datagram_channels_credential_checks_and_owned_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="ns01-ctrl-synth-") as td:
            root=Path(td)
            ctrl=root/"ctrl";ctrl.mkdir(mode=0o700)
            clients=root/"clients";clients.mkdir(mode=0o700)
            f=Mock(ctrl/"fixture0")
            try:
                with m.PrivateWpaControl(armed=True,server_path=f.path,client_dir=clients,expected_pid=os.getpid(),expected_uid=os.geteuid(),lease=Lease()) as c:
                    self.assertEqual(c.request(b"PING"),b"PONG\n")
                    self.assertEqual(c.event(time.monotonic()+2),b"<3>P2P-GROUP-STARTED fixture client")
                    self.assertNotEqual(f.event_path,f.command_path)
                    with self.assertRaises(m.ControlError):c.request(b"PING\n")
                self.assertEqual(list(clients.iterdir()),[])
                self.assertFalse(f.errors)
                self.assertTrue(f.path.exists())
            finally:f.close()
    def test_daemon_socket_disappears_replacement_and_owned_client_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="ns01-ctrl-synth-") as td:
            root=Path(td);ctrl=root/"ctrl";ctrl.mkdir(mode=0o700)
            clients=root/"clients";clients.mkdir(mode=0o700)
            f=Mock(ctrl/"fixture0")
            c=m.PrivateWpaControl(armed=True,server_path=f.path,client_dir=clients,expected_pid=os.getpid(),expected_uid=os.geteuid(),lease=Lease())
            try:
                f.close()
                f2=Mock(ctrl/"fixture0")
                try:
                    with self.assertRaises(m.ControlError) as e:c.request(b"PING")
                    self.assertEqual(str(e.exception),"ControlSocketReplaced")
                    self.assertTrue(c.close())
                    self.assertTrue(f2.path.exists())
                    self.assertEqual(list(clients.iterdir()),[])
                finally:f2.close()
            finally:c.close()
    def test_wrong_sender_credentials_denied_and_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="ns01-ctrl-synth-") as td:
            root=Path(td);ctrl=root/"ctrl";ctrl.mkdir(mode=0o700)
            clients=root/"clients";clients.mkdir(mode=0o700)
            f=Mock(ctrl/"fixture0")
            try:
                with self.assertRaises(m.ControlError) as e:
                    m.PrivateWpaControl(armed=True,server_path=f.path,client_dir=clients,expected_pid=os.getpid()+1000000,expected_uid=os.geteuid(),lease=Lease())
                self.assertEqual(str(e.exception),"ControlPeerMismatch")
                self.assertEqual(list(clients.iterdir()),[])
            finally:f.close()
    def test_owner_revocation_and_replaced_or_symlink_path(self):
        with tempfile.TemporaryDirectory(prefix="ns01-ctrl-synth-") as td:
            root=Path(td);ctrl=root/"ctrl";ctrl.mkdir(mode=0o700)
            clients=root/"clients";clients.mkdir(mode=0o700);f=Mock(ctrl/"fixture0")
            lease=Lease()
            try:
                with m.PrivateWpaControl(armed=True,server_path=f.path,client_dir=clients,expected_pid=os.getpid(),expected_uid=os.geteuid(),lease=lease) as c:
                    lease.alive=False
                    with self.assertRaises(m.ControlError) as e:c.request(b"PING")
                    self.assertEqual(str(e.exception),"ExclusiveLeaseLost")
                fake=ctrl/"fixture1";fake.symlink_to(f.path)
                with self.assertRaises(m.ControlError):
                    m.PrivateWpaControl(armed=True,server_path=fake,client_dir=clients,expected_pid=os.getpid(),expected_uid=os.geteuid(),lease=Lease())
                self.assertEqual(list(clients.iterdir()),[])
            finally:f.close()
if __name__=="__main__":unittest.main()

class StockReplies(unittest.TestCase):
    def wire(self, replies, pid=41):
        from unittest.mock import Mock
        ch=object.__new__(m.Channel)
        ch.pid=41
        ch.uid=0
        ch.check=Mock()
        ch.sock=Mock()
        ch.sock.send.side_effect=len
        credentials=[(socket.SOL_SOCKET,socket.SCM_CREDENTIALS,m.struct.pack("3i",pid,0,0))]
        ch.sock.recvmsg.side_effect=[(data,credentials,0,None) for data in replies]
        ctrl=object.__new__(m.PrivateWpaControl)
        ctrl.requests=ch
        return ctrl

    def test_empty_station_list_then_one_authorized_peer(self):
        from p2p_l2_measurement import _station_state
        mac="02:00:00:00:00:01"
        row=mac.encode()+b"\nflags=[AUTH][ASSOC][AUTHORIZED]\n"
        c=self.wire([b"",row,b""])
        self.assertFalse(_station_state(c,mac))
        self.assertTrue(_station_state(c,mac))
        for failure in (b"FAIL\n",b"02:00:00:00:00:02\n"):
            with self.assertRaises(RuntimeError):
                _station_state(self.wire([row,failure]),mac)

    def test_empty_cache_allows_only_one_authorized_scan(self):
        from isolated_p2p_control import targeted_bss
        c=self.wire([b"",b"OK\n",b"bssid=02:00:00:00:00:02\nfreq=2412\nage=0\n"
                     b"flags=[WPA2-PSK-CCMP][P2P]\nie=00094449524543542d4162dd12506f9a090202000001030600020000000001"])
        c.event=lambda deadline:b"<3>CTRL-EVENT-SCAN-RESULTS"
        self.assertEqual(targeted_bss(c,ssid=b"DIRECT-Ab",bssid="02:00:00:00:00:02",
            offered_mac="02:00:00:00:00:01",freq=2412,owner_guard=lambda:True,
            allow_directed_scan=True),"02:00:00:00:00:01")
        self.assertEqual(c.requests.sock.send.call_count,3)

    def test_empty_still_requires_credentials_and_exact_command(self):
        for cmd,pid in [(b"STA-FIRST",42),(b"PING",41),(b"BSS FIRST",41),(b"STATUS",41)]:
            with self.assertRaises(m.ControlError):
                self.wire([b""],pid).request(cmd)
