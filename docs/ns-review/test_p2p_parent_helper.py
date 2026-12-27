"""No systemd process, root commands or network; fixed argv and socket mocks."""
import unittest
import p2p_parent_helper as n
class Tests(unittest.TestCase):
    def test_command_is_fixed_root_entry_and_watchdog(self):
        unit="liquidsend-p2p-"+"a"*32+".service"
        cmd=n.service_command(unit)
        self.assertEqual(cmd[-4:],[n.PY,"-I","-B",n.HELPER,"--serve"][-4:])
        self.assertIn("--property=RuntimeMaxSec=80s",cmd)
        self.assertIn("--property=KillMode=control-group",cmd)
        self.assertIn("--property=RestrictAddressFamilies=AF_UNIX AF_NETLINK AF_INET AF_INET6 AF_PACKET",cmd)
        self.assertIn("--property=ExecStopPost="+n.PY+" -I -B "+n.HELPER+" --cleanup",cmd)
        with self.assertRaises(n.Blocked):n.service_command("../arbitrary")
    def test_unarmed_or_missing_install_starts_nothing(self):
        for armed,local,present in ((False,True,True),(True,False,True),(True,True,False)):
            with self.assertRaises(n.Blocked):
                n.ParentHelper(armed=armed,owner_local=lambda:local,device="fixture",peer={},
                    process_factory=lambda *a,**k:self.fail(),install_check=lambda:present)


class WatchdogProof(unittest.TestCase):
    def test_exact_stoppost_on_sigkill_or_timeout(self):
        record=(n.PY,[n.PY,"-I","-B",n.HELPER,"--cleanup"],False,100,10,200,20,55,1,0)
        self.assertTrue(n.stop_post_verified("failed",0,0,[record]))
        for args in (("active",0,0,[record]),("failed",4,0,[record]),("failed",0,5,[record]),
                     ("failed",0,0,[]),("failed",0,0,[record[:-1]+(1,)]),
                     ("failed",0,0,[record[:6]+(0,)+record[7:]])):
            self.assertFalse(n.stop_post_verified(*args))

class ReceivedSocketPolicy(unittest.TestCase):
    def test_fd_must_be_exact_tcp_and_bound_device(self):
        import socket
        from types import SimpleNamespace
        ep=("192.168.4.1",123)
        values={socket.SO_TYPE:socket.SOCK_STREAM,socket.SO_PROTOCOL:socket.IPPROTO_TCP,
                 socket.SO_BINDTODEVICE:b"fixture\0",socket.SO_DONTROUTE:1}
        s=SimpleNamespace(family=socket.AF_INET,getsockopt=lambda level,key,*a:values[key],getpeername=lambda:ep)
        self.assertTrue(n.received_socket_ok(s,ep,"fixture"))
        for key,value in ((socket.SO_TYPE,socket.SOCK_SEQPACKET),(socket.SO_PROTOCOL,17),(socket.SO_BINDTODEVICE,b"other\0"),(socket.SO_DONTROUTE,0)):
            before=values[key];values[key]=value
            self.assertFalse(n.received_socket_ok(s,ep,"fixture"));values[key]=before
        self.assertFalse(n.received_socket_ok(s,("192.168.4.2",123),"fixture"))

class MeasurementCompletion(unittest.TestCase):
    def test_stop_post_is_independent_of_measurement_result(self):
        from unittest.mock import Mock
        from p2p_l2_parent import MeasurementHelper
        for reply,exitcode,expected in [(b"D",0,True),(b"E:CalibrationCleanupUnverified",2,False),
                                        (b"D",2,False),(b"Y",0,False)]:
            helper=MeasurementHelper(armed=True,role="client",owner_local=lambda:True,
                install_check=lambda:True,device="fixture",peer=None)
            helper.endpoint=("L2",0)
            helper.deadline=n.time.monotonic()+20
            helper.proc=Mock(returncode=exitcode)
            helper.observer=Mock()
            helper.observer.finish.return_value=True
            helper.channel=wire=Mock()
            wire.recv.return_value=(reply,None)
            helper._prove_cleanup=lambda:True
            self.assertTrue(helper.stop_owned())  # rollback must still proceed
            self.assertIs(helper.observation_ok,expected)
            self.assertEqual(wire.send.call_count,2 if reply==b"D" else 1)
