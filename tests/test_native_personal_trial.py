"""Only synthetic IPC and dry-run checks, never system network/radio interactions."""
import importlib.util
from pathlib import Path
import subprocess
import struct
import unittest

path=Path(__file__).resolve().parents[1]/"scripts/native-share-personal-trial.py"
spec=importlib.util.spec_from_file_location("trial",path)
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)

class TestTrial(unittest.TestCase):
    def test_private_record(self):
        ssid=b"DIRECT-TEST";psk=b"fixture-password"
        raw=bytearray(b"P2P1"+struct.pack(">BBH",len(ssid),len(psk),12345)+b"02:00:00:00:00:01"+ssid+psk)
        self.assertEqual(trial.parameter_frame(raw,len(raw)),(ssid,psk.decode(),"02:00:00:00:00:01",12345,None))
        for n in (0,len(raw)-1,len(raw)+1,129):
            with self.assertRaises(ValueError): trial.parameter_frame(raw,n)
        raw[0]=0
        with self.assertRaises(ValueError): trial.parameter_frame(raw,len(raw))
    def test_default_and_unarmed_never_touch_system(self):
        for args,ok in [([],True),(["--run"],False),(["--preflight"],False)]:
            r=subprocess.run(["/usr/bin/python3","-B",str(path),*args],capture_output=True,timeout=3)
            self.assertEqual(r.returncode==0,ok)
            self.assertNotIn(b"TRIAL_READY",r.stdout)
    def test_handoff_requires_exact_request(self):
        class Bad:
            def recv(self,_):return b"unexpected"
        with self.assertRaises(ValueError):trial.handoff_socket(Bad(),lambda: self.fail("must not connect"))

if __name__=="__main__":unittest.main()

class TestWrapper(unittest.TestCase):
    def test_wrapper_dry_run(self):
        r=subprocess.run(["/usr/bin/python3","-B",str(path.with_name("native-share-g6-local.py")),"--dry-run"],capture_output=True,timeout=3)
        self.assertEqual(r.returncode,0)
        self.assertNotIn(b"TRIAL_READY",r.stdout)
    def test_unique_active_managed_selection(self):
        wrapper_path=path.with_name("native-share-g6-local.py")
        spec=importlib.util.spec_from_file_location("wrapper",wrapper_path)
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        class Net:
            ROOT="root";NM="nm";DEV="device"
            def __init__(self,devices):self.devices=devices
            def PrivateBus(self):return self
            def close(self):pass
            def prop(self,d,i,k):
                if d=="root":return list(self.devices)
                return self.devices[d][k]
        good={"DeviceType":2,"Managed":True,"State":100,"ActiveConnection":"owned"}
        skip={"DeviceType":1,"Managed":True,"State":100,"ActiveConnection":"other"}
        self.assertEqual(mod.select_station(Net({"a":good,"b":skip})),"a")
        with self.assertRaises(ValueError):mod.select_station(Net({"a":good,"b":good}))

class HonorPrivateRecord(unittest.TestCase):
    def test_p2p2_requires_explicit_permission_and_exact_mhz(self):
        ssid=b"DIRECT-TEST";psk=b"AbCd1234"
        def frame(freq):
            return bytearray(b"P2P2"+struct.pack(">BBHI",len(ssid),len(psk),12345,freq)+b"02:13:24:35:46:57"+ssid+psk)
        valid=frame(5180)
        with self.assertRaises(ValueError):trial.parameter_frame(valid,len(valid))
        self.assertEqual(trial.parameter_frame(valid,len(valid),True),(ssid,psk.decode(),"02:13:24:35:46:57",12345,5180))
        unspecified=frame(0)
        self.assertEqual(trial.parameter_frame(unspecified,len(unspecified),True)[-1],0)
        with self.assertRaises(ValueError):trial.parameter_frame(unspecified,len(unspecified))
        for f in (1,6,5000,5185,5955,7115):
            raw=frame(f)
            with self.assertRaises(ValueError):trial.parameter_frame(raw,len(raw),True)

class OwnerConsent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec=importlib.util.spec_from_file_location("gatt",path.with_name("native-share-auth-gatt.py"))
        cls.gatt=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.gatt)
    def scope(self,candidate=False,review=False):
        from types import SimpleNamespace
        return SimpleNamespace(allow_honor_ble_protected=True,allow_ssid_psk_candidate=candidate,
            allow_local_schema_review=review,allow_private_secret_agent=True,allow_private_p2p_helper=False,trial_fixture_name="fixture.png",trial_fixture_size=275)
    def test_one_confirmation_after_number(self):
        from unittest.mock import patch
        from io import StringIO
        with patch("builtins.input",side_effect=["1","确认"]) as ask,patch("sys.stdout",new_callable=StringIO) as out:
            self.assertEqual(self.gatt.select_owner_peer([("private-path","fixture")]),"private-path")
            self.assertTrue(self.gatt.confirm_owner_trial(self.scope()))
            self.assertEqual(ask.call_count,2)
            self.assertNotIn("private-path",out.getvalue())
            self.assertNotIn("伪同名AP",out.getvalue())
            for x in ("MAC","认证加密BLE","90秒","DHCP","fixture.png","证书指纹","Polkit"):
                self.assertIn(x,out.getvalue())
    def test_candidate_and_schema_only_if_flagged(self):
        from unittest.mock import patch
        from io import StringIO
        with patch("builtins.input",return_value="确认") as ask,patch("sys.stdout",new_callable=StringIO) as out:
            self.assertTrue(self.gatt.confirm_owner_trial(self.scope(True,True)))
            self.assertEqual(ask.call_count,1)
            self.assertIn("伪同名AP",out.getvalue())
            self.assertIn("顶层短字段名",out.getvalue())
    def test_cancel_and_invalid_device(self):
        from unittest.mock import patch
        for bad in ("", "cancel","0","2","a"):
            with patch("builtins.input",return_value=bad):
                self.assertIsNone(self.gatt.select_owner_peer([("private","fixture")]))
        for bad in ("", "no","同意本次切换"):
            with patch("builtins.input",return_value=bad):
                self.assertFalse(self.gatt.confirm_owner_trial(self.scope()))
    def test_non_tty_gatt_refuses(self):
        args=["--run","--confirm-owner-device","--allow-local-wifi-mac-disclosure",
              "--allow-authenticated-p2p-decode","--decoder","/tmp/fixture",
              "--pick-paired-device","--allow-trial-transfer","--trial-handoff-fd","3",
              "--owner-trial-confirmation","--trial-fixture-name","fixture.png","--trial-fixture-size","275",
              "--allow-honor-ble-protected","--allow-private-secret-agent"]
        r=subprocess.run(["/usr/bin/python3","-B",str(path.with_name("native-share-auth-gatt.py")),*args],capture_output=True,timeout=3)
        self.assertNotEqual(r.returncode,0)
        self.assertNotIn(b"TRIAL_READY",r.stdout)


class LocalDisclosedMacFrame(unittest.TestCase):
    def test_exact_private_mac_preface(self):
        self.assertEqual(trial.disclosed_mac_frame(b"MAC1"+bytes([2,0,0,0,0,7]),10),"02:00:00:00:00:07")
        for raw in (b"BAD1"+bytes([2,0,0,0,0,7]),b"MAC1"+bytes(6),
                    b"MAC1"+bytes([3,0,0,0,0,7]),b"MAC1"+bytes([2,0,0,0,0,0]),b"MAC1"):
            with self.subTest(n=len(raw)),self.assertRaises(ValueError):trial.disclosed_mac_frame(raw,len(raw))

class ReceiveHandoff(unittest.TestCase):
    def test_timed_socket_is_blocking_at_transfer_and_local_copy_closes(self):
        import os, socket
        from types import SimpleNamespace
        for fail in (False, True):
            stream, other = socket.socketpair()
            with other:
                stream.settimeout(3)
                self.assertFalse(os.get_blocking(stream.fileno()))
                def sendmsg(data, ancillary):
                    fd = ancillary[0][2][0]
                    self.assertTrue(os.get_blocking(fd))
                    if fail:
                        raise OSError("synthetic")
                    return len(data[0])
                def connect():
                    return stream
                connect.endpoint = ("192.168.1.1", 4567)
                ctl = SimpleNamespace(recv=lambda _: b"C", sendmsg=sendmsg)
                if fail:
                    with self.assertRaises(OSError):
                        trial.handoff_socket(ctl, connect)
                else:
                    trial.handoff_socket(ctl, connect)
                self.assertEqual(stream.fileno(), -1)

    def test_snapshot_does_not_promote_pending_cleanup(self):
        from pathlib import Path
        from unittest.mock import Mock
        net = Mock()
        journal=net.LocalRecoveryJournal.return_value
        journal.path=Path("/synthetic/rollback-status.json")
        net._local_snapshot.return_value="a"*64
        net.PrivateBus.return_value.prop.return_value=[]
        for state,code in (("pending",2),("unverified",2),("restored",0)):
            journal.read.return_value={"state":state,"baseline_sha256":"a"*64}
            self.assertEqual(trial.verify_local(net,journal.path),code)
        journal.write.assert_not_called()
