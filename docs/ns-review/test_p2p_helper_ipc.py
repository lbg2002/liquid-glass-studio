"""Actual local socketpair IPC only. No systemd, wireless, or privilege."""
import os
import socket
import time
import unittest
import p2p_helper_ipc as n
class Tests(unittest.TestCase):
    def test_actual_seqpacket_and_fd(self):
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET);one=n.Channel(a);two=n.Channel(b)
        rd,wr=os.pipe()
        try:
            one.send(b"S",rd)
            frame,fd=two.recv(time.monotonic()+1)
            self.assertEqual(frame,b"S")
            self.assertFalse(os.get_inheritable(fd))
            os.write(wr,b"fixture");self.assertEqual(os.read(fd,7),b"fixture");os.close(fd)
        finally:
            os.close(rd);os.close(wr);one.close();two.close()
    def test_prepare_rejects_any_arbitrary_path(self):
        with self.assertRaises(n.Blocked):n.parse_prepare(b'{"device":"/etc/passwd","base":"fixture","index":2,"local_mac":"02:00:00:00:00:01"}')
        x=n.parse_prepare(b'{"device":"/org/freedesktop/NetworkManager/Devices/2","base":"fixture","index":2,"local_mac":"02:00:00:00:00:01"}')
        self.assertEqual(x["base"],"fixture")
    def test_duplicate_and_oversize_refused(self):
        with self.assertRaises(n.Blocked):n._obj(b'{"x":1,"x":2}')
        with self.assertRaises(n.Blocked):n._obj(b"a"*513)
    def test_exact_join_shape(self):
        data={"ssid_hex":b"DIRECT-fixture".hex(),"psk":"only-fixture","offered_mac":"02:00:00:00:00:03",
             "ap_bssid":"02:00:00:00:00:02","frequency":5180,"port":123,
             "allow_directed_scan":True,"allow_gateway_candidate":True}
        self.assertEqual(n.parse_join(n.encode_obj(data))["psk"],b"only-fixture")
        data["frequency"]=1
        with self.assertRaises(n.Blocked):n.parse_join(n.encode_obj(data))

    def test_error_enum_cannot_expose_arbitrary_data(self):
        self.assertEqual(n.error_frame(ValueError("fixture-private-value")),b"E:UnknownFailure")
        self.assertEqual(n.parse_error(b"E:SharedOwnershipNotReleased"),"SharedOwnershipNotReleased")
        self.assertEqual(n.parse_error(b"E:private-value"),"UnknownFailure")
