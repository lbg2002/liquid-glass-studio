import socket
import threading
import unittest
from unittest.mock import patch
import owned_p2p as n

class Tests(unittest.TestCase):
    def test_disarmed(self):
        with self.assertRaises(n.Refused), n.open_session(device=None,peer=None,local_cidr=None,
            remote=None,port=None,isolation_check=None,_bus=lambda:self.fail()): pass

    def test_fallback_double_consent(self):
        with self.assertRaises(n.Refused), n.temporary_station(armed=True,device=None,ssid=None,psk=None,
            ap_path=None,wired_guard=lambda:True,verify_restored=None,_bus=lambda:self.fail()): pass

    def test_fallback_no_wired(self):
        with self.assertRaises(n.Refused), n.temporary_station(armed=True,allow_wifi_interruption=True,
            device=None,ssid=None,psk=None,ap_path=None,wired_guard=lambda:False,
            verify_restored=lambda *a:True,_bus=lambda:self.fail()): pass

    def test_owned_loopback(self):
        with socket.socket() as server:
            server.bind(('127.0.0.1',0))
            server.listen(1)
            with n._connect(('lo',socket.if_nametoindex('lo')),'127.0.0.1',
                            '127.0.0.1',server.getsockname()[1]) as client:
                with server.accept()[0] as peer:
                    client.sendall(b'fixture')
                    self.assertEqual(peer.recv(7),b'fixture')

    def test_wrong_index(self):
        with self.assertRaises(n.Refused):
            n._connect(('lo',-1),'127.0.0.1','127.0.0.1',1)

if __name__=='__main__': unittest.main()

class StationTxn(unittest.TestCase):
    def run_case(self,fail,interactive_rollback_denied=False,need_auth=False,nonvolatile=False,agent_unserved=False):
        dev=n.ROOT+'/Devices/2'; ap=n.ROOT+'/AccessPoint/4'
        events=[]
        class B:
            class G:
                @staticmethod
                def Variant(sig,v):return v
            def close(self):events.append('close')
            def prop(self,obj,iface,key):
                return {'DeviceType':2,'State':(2 if obj=='new' else 100),
                    'ActiveConnection':('new' if 'activate' in events else 'old'),
                    'Uuid':(self.ident if obj=='new' else 'original'),
                    'Checkpoints':[],'AccessPoints':[ap],'Ssid':b'synthetic',
                    'Devices':[dev],'Connection':'profile','ActiveAccessPoint':ap,
                    'Default':False,'Default6':False,'Flags':(1 if nonvolatile else 5),'Unsaved':True,'Filename':(n._RAM_DIRECTORY+'/LiquidSend-private-station-'+str(self.ident)+'.nmconnection'), 'StateReason':((60,7) if need_auth else (100,0))}[key]
            ident=None
            def call(self,obj,i,m,v,*,interactive=False):
                if m=='CheckpointCreate':
                    self_outer.assertEqual(interactive,interactive_rollback_denied)
                    self_outer.assertEqual(v,([dev],90,0));events.append('checkpoint');return ('cp',)
                if m=='AddAndActivateConnection2':
                    cfg,chosen,point,opts=v
                    self_outer.assertEqual((chosen,point),(dev,ap))
                    self_outer.assertTrue(cfg['ipv4']['never-default'])
                    self_outer.assertEqual(cfg['802-11-wireless-security']['psk-flags'],3)
                    self_outer.assertNotIn('psk',cfg['802-11-wireless-security'])
                    self_outer.assertEqual(cfg['connection']['auth-retries'],1)
                    self_outer.assertFalse(cfg['connection']['autoconnect'])
                    self_outer.assertEqual(cfg['802-11-wireless']['assigned-mac-address'],'02:00:00:00:00:02')
                    self_outer.assertEqual(opts,{'persist':'volatile','bind-activation':'dbus-client'})
                    self.ident=cfg['connection']['uuid'];events.append('activate')
                    if fail: raise RuntimeError('simulated')
                    return 'profile','new',{}
                assert m=='CheckpointRollback' and v==('cp',)
                self_outer.assertEqual(interactive,interactive_rollback_denied)
                events.append('rollback')
                if interactive_rollback_denied:raise RuntimeError("synthetic polkit denial")
                return ({dev:0},)
        self_outer=self
        class Agent:
            def __init__(self,bus,**kwargs):
                self_outer.assertTrue(kwargs["armed"])
                self_outer.assertEqual(kwargs["psk"],"test-only123")
                self_outer.assertEqual(kwargs["bssid"],bytes([2,0,0,0,0,1]))
                self_outer.assertEqual(kwargs["local_mac"],"02:00:00:00:00:02")
            def start(self):events.append("agent-start")
            def confirm_profile(self,path):self_outer.assertEqual(path,"profile")
            def served_once(self):return not agent_unserved
            def close(self):events.append("agent-close");return True
        def run():
            with patch.object(n,"_runtime_profile_directory",return_value=1),patch.object(n,"_runtime_profile_file",return_value="fixture"),patch.object(n,"_runtime_profile_removed",return_value=True),patch.object(n,"_unique_ap",return_value=ap),patch.object(n,"_local_station_mac",return_value=("fixture",1,"02:00:00:00:00:02")),n.temporary_station(armed=True,allow_wifi_interruption=True,device=dev,ssid=b'synthetic',
                psk='test-only123',ap_path=ap,wired_guard=lambda:True,allow_private_secret_agent=True,
                expected_bssid='02:00:00:00:00:01',local_mac='02:00:00:00:00:02',_agent_factory=Agent,
                verify_restored=lambda device,uid:(device,uid)==(dev,'original'),_bus=B,
                allow_interactive_checkpoint=interactive_rollback_denied,
                profile_removed=lambda path:path=="profile" and "rollback" in events):
                events.append('usable')
        if fail or need_auth or nonvolatile or agent_unserved:
            with self.assertRaises(n.Refused) as e:run()
            self.assertEqual(e.exception.code,"ProfileActivateFailed" if fail else
                "ProfileSecretRequested" if need_auth else "ProfileFlagsMismatch" if nonvolatile else "ProfileSecretAgentNotUsed")
        elif interactive_rollback_denied:
            with patch.object(n.time,"sleep",side_effect=lambda _:events.append("wait_auto")):run()
        else:run()
        self.assertEqual(events,['checkpoint','agent-start','activate']+([] if fail or need_auth or nonvolatile or agent_unserved else ['usable'])+['rollback']+
                         (['close','wait_auto','agent-close'] if interactive_rollback_denied else ['agent-close','close']))
    def test_txn_normal(self):self.run_case(False)
    def test_txn_activation_timeout(self):self.run_case(True)
    def test_txn_need_auth_stops_once_and_rolls_back(self):self.run_case(False,need_auth=True)
    def test_txn_nonvolatile_profile_rejected_and_rolled_back(self):self.run_case(False,nonvolatile=True)
    def test_txn_agent_not_used_refuses_lease(self):self.run_case(False,agent_unserved=True)
    def test_user_interactive_rollback_denial_waits_for_server_checkpoint(self):self.run_case(False,True)

class GatewayCandidate(unittest.TestCase):
    rows=[{'address':'192.168.111.2','prefix':24}]
    def resolve(self,gw,host=None,allow=False,rows=None):
        return n._gateway_target(gw,self.rows if rows is None else rows,
             authenticated_host=host,allow_session_gateway_candidate=allow)
    def test_default_closed(self):
        with self.assertRaises(n.Refused):self.resolve('192.168.111.1')
        with self.assertRaises(n.Refused), n.station_streams(armed=True,allow_wifi_interruption=True,
            device=None,wired=None,ssid=None,psk=None,authenticated_bssid=None,port=123): pass
    def test_candidate(self):
        self.assertEqual(self.resolve('192.168.111.1',allow=True),('192.168.111.1','192.168.111.2'))
    def test_strict_host_kept(self):
        self.assertEqual(self.resolve('192.168.111.1',host='192.168.111.1'),('192.168.111.1','192.168.111.2'))
        with self.assertRaises(n.Refused):self.resolve('192.168.111.1',host='192.168.111.3',allow=True)
    def test_reject_invalid_ranges(self):
        for x in ('', '192.168.111.2','192.168.111.255','192.168.111.0','192.168.112.1','8.8.8.8','localhost'):
            with self.subTest(x=x),self.assertRaises(n.Refused):self.resolve(x,allow=True)
        with self.assertRaises(n.Refused):self.resolve('192.168.111.1',allow=True,rows=self.rows*2)

class LocalRecoveryTests(unittest.TestCase):
    def test_journal_is_private_atomic_and_crash_pending_survives(self):
        import tempfile,os,subprocess,sys,json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            os.chmod(td,0o700)
            module=Path(__file__).with_name("owned_p2p.py")
            code=("import importlib.util,os; s=importlib.util.spec_from_file_location('net',"+repr(str(module))+");"
                  "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                  "j=m.LocalRecoveryJournal("+repr(td)+");j.write('pending','a'*64);os._exit(99)")
            result=subprocess.run([sys.executable,"-B","-c",code])
            self.assertEqual(result.returncode,99)
            # Process died without finally: durable private pending record.
            spec=__import__("importlib.util",fromlist=["spec_from_file_location"]).spec_from_file_location("local_net",module)
            net=__import__("importlib.util",fromlist=["module_from_spec"]).module_from_spec(spec);spec.loader.exec_module(net)
            journal=net.LocalRecoveryJournal(td)
            self.assertEqual(journal.read()["state"],"pending")
            self.assertEqual(journal.path.stat().st_mode&0o777,0o600)
            self.assertNotIn("psk",journal.path.read_text())
            # Synthetic supervisor verifies equal baseline after a modeled
            # server-owned checkpoint timeout; never claims actual NM tested.
            expected=journal.read()["baseline_sha256"]
            journal.write("restored" if expected=="a"*64 else "unverified",expected)
            self.assertEqual(journal.read()["state"],"restored")

class LocalDnsSnapshotTests(unittest.TestCase):
    def test_ipv6_equivalent_property_is_mandatory_and_ordered(self):
        from types import SimpleNamespace
        class B:
            def __init__(self,values):
                self.values=values;self.calls=[]
            def prop(self,obj,iface,key):
                self.calls.append((iface,key))
                if obj==n.ROOT:return ["ac"]
                if obj=="ac":
                    return {"Uuid":"fixture-id","Vpn":False,"Devices":["dev"],
                            "Default":True,"Default6":True,"Ip4Config":"v4","Ip6Config":"v6"}[key]
                if obj=="v4" and key=="NameserverData":return [{"address":"192.0.2.1"}]
                if obj=="v6" and key=="Nameservers":return self.values
                raise AssertionError("unsupported property")
        a=[list(bytes.fromhex("20010db8000000000000000000000001")),
           list(bytes.fromhex("20010db8000000000000000000000002"))]
        with patch("subprocess.run",return_value=SimpleNamespace(stdout=b"[]")),patch.object(n.Path,"read_bytes",return_value=b"fixture"):
            bus=B(a)
            digest=n._local_snapshot(bus)
            self.assertIn((n.NM+".IP4Config","NameserverData"),bus.calls)
            self.assertIn((n.NM+".IP6Config","Nameservers"),bus.calls)
            self.assertNotIn((n.NM+".IP6Config","NameserverData"),bus.calls)
            self.assertNotEqual(digest,n._local_snapshot(B(list(reversed(a)))))
            with self.assertRaises(n.Refused):n._local_snapshot(B([[0]*15]))
            with self.assertRaises(n.Refused):n._local_snapshot(B([[256]*16]))
            with self.assertRaises(n.Refused):n._local_snapshot(B(None))


class SecretContract(unittest.TestCase):
    def test_real_libnm_variant_contract(self):
        import gi
        gi.require_version("NM","1.0")
        from gi.repository import NM,GLib
        cfg=n._station_profile(GLib.Variant,"10c8f89f-b58b-483c-aaba-27aef32ae8c2",b"synthetic","02:00:00:00:00:02")
        connection=NM.SimpleConnection.new_from_dbus(GLib.Variant("a{sa{sv}}",cfg))
        self.assertTrue(connection.verify())
        self.assertEqual(connection.get_setting_wireless().get_cloned_mac_address(),"02:00:00:00:00:02")
        sec=connection.get_setting_wireless_security()
        self.assertIsNone(sec.get_psk())
        self.assertEqual(int(sec.get_psk_flags()),3)
        # Synthetic agent resolution only: even if a secret is present in
        # memory after activation, the flags prevent keyfile serialization.
        sec.set_property("psk","fixture-password")
        self.assertTrue(connection.verify_secrets())
        keyfile=NM.keyfile_write(connection,NM.KeyfileHandlerFlags.NONE)
        serialized=keyfile.to_data()[0]
        self.assertNotIn("fixture-password",serialized)
        self.assertNotIn("psk",keyfile.get_keys("wifi-security")[0] if keyfile.has_group("wifi-security") else [])
        self.assertEqual(int(sec.get_wps_method()),1)
        self.assertEqual(connection.get_setting_connection().get_auth_retries(),1)
        self.assertFalse(connection.get_setting_connection().get_autoconnect())
    def test_need_auth_and_fixed_reasons(self):
        from types import SimpleNamespace
        for ds,reason,acs,expected in ((60,7,1,"ProfileSecretRequested"),(120,7,4,"ProfileNoSecrets"),
             (120,8,4,"ProfileSupplicantDisconnect"),(120,9,4,"ProfileSupplicantConfigFailed"),
             (120,10,4,"ProfileSupplicantFailed"),(120,11,4,"ProfileSupplicantTimeout"),
             (120,53,4,"ProfileSsidNotFound"),(120,5,4,"ProfileIpConfigFailed")):
            b=SimpleNamespace(prop=lambda obj,iface,key: {"State":acs,"ActiveConnection":"active","StateReason":(ds,reason)}[key])
            with self.subTest(expected=expected),self.assertRaises(n.Refused) as e:
                n._association_status(b,"dev","active")
            self.assertEqual(e.exception.code,expected)


class TransientSecret(unittest.TestCase):
    def test_system_owned_secret_request_is_bounded(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        state=[60]
        b=SimpleNamespace(prop=lambda obj,iface,key: {"State":1,"ActiveConnection":"active","StateReason":(state[0],0)}[key])
        since=[None]
        with patch.object(n.time,"monotonic",side_effect=[10,10.1,11.01]):
            self.assertEqual(n._association_status(b,"dev","active",since),1)
            self.assertEqual(n._association_status(b,"dev","active",since),1)
            with self.assertRaises(n.Refused) as e:n._association_status(b,"dev","active",since)
            self.assertEqual(e.exception.code,"ProfileSecretRequested")
        state[0]=50
        self.assertEqual(n._association_status(b,"dev","active",since),1)
        self.assertIsNone(since[0])
    def test_pending_exact_uuid_device_only(self):
        from types import SimpleNamespace
        f=n.LocalFence.__new__(n.LocalFence)
        f.station="station";f.old="old";f.pending=("ours","profile","new");f.other_uuids={"previous"}
        f.bus=SimpleNamespace(prop=lambda obj,iface,key: {"ActiveConnection":"old","ActiveConnections":["old","new"],
              "Uuid":"ours","Connection":"profile","Devices":["station"],"DeviceType":2}[key])
        self.assertTrue(f())
        f.pending=("different","profile","new")
        self.assertFalse(f())
        f.pending=("ours","profile","new")
        f.bus=SimpleNamespace(prop=lambda obj,iface,key: {"ActiveConnection":"old","ActiveConnections":["old","new"],
              "Uuid":"ours","Connection":"profile","Devices":["wrong"],"DeviceType":2}[key])
        self.assertFalse(f())


class RuntimeProfileGuard(unittest.TestCase):
    def test_ram_profile_no_authorization(self):
        dev=n.ROOT+"/Devices/2";ap=n.ROOT+"/AccessPoint/4"
        with self.assertRaises(n.Refused) as e,n.temporary_station(armed=True,allow_wifi_interruption=True,
                device=dev,ssid=b"synthetic",psk="fixture-passphrase",ap_path=ap,
                wired_guard=lambda:True,verify_restored=lambda *a:True,_bus=lambda:self.fail("must not open bus")):
            pass
        self.assertEqual(e.exception.code,"ProfileSecretAgentApprovalRequired")
    def test_runtime_path_exact_tmpfs_root_regular_0600(self):
        from types import SimpleNamespace
        import stat
        ident="10c8f89f-b58b-483c-aaba-27aef32ae8c2"
        path=n._RAM_DIRECTORY+"/LiquidSend-private-station-"+ident+".nmconnection"
        def st(mode,uid=0,links=1,dev=5):
            return SimpleNamespace(st_mode=mode,st_uid=uid,st_nlink=links,st_dev=dev)
        with patch.object(n,"_runtime_profile_directory",return_value=5),patch.object(n,"_tmpfs_path",return_value=True):
            with patch.object(n.os,"lstat",return_value=st(stat.S_IFREG|0o600)):
                self.assertEqual(n._runtime_profile_file(path,ident),path)
                with self.assertRaises(n.Refused):n._runtime_profile_file("/etc/"+path.split("/")[-1],ident)
            for bad in (st(stat.S_IFLNK|0o600),st(stat.S_IFREG|0o644),st(stat.S_IFREG|0o600,uid=1),st(stat.S_IFREG|0o600,links=2),st(stat.S_IFREG|0o600,dev=6)):
                with patch.object(n.os,"lstat",return_value=bad),self.assertRaises(n.Refused):n._runtime_profile_file(path,ident)
        with patch.object(n,"_runtime_profile_directory",return_value=5),patch.object(n,"_tmpfs_path",return_value=False),patch.object(n.os,"lstat",return_value=st(stat.S_IFREG|0o600)),self.assertRaises(n.Refused):
            n._runtime_profile_file(path,ident)
    def test_runtime_directory_and_removal(self):
        from types import SimpleNamespace
        import stat
        dir_stat=SimpleNamespace(st_mode=stat.S_IFDIR|0o755,st_uid=0,st_dev=5)
        with patch.object(n.os,"lstat",return_value=dir_stat),patch.object(n,"_tmpfs_path",return_value=True):
            self.assertEqual(n._runtime_profile_directory(),5)
            self.assertFalse(n._runtime_profile_removed("/fixture"))
        with patch.object(n.os,"lstat",return_value=dir_stat),patch.object(n,"_tmpfs_path",return_value=False),self.assertRaises(n.Refused):
            n._runtime_profile_directory()
        with patch.object(n.os,"lstat",side_effect=FileNotFoundError):
            self.assertTrue(n._runtime_profile_removed("/fixture"))


class LocalMacTests(unittest.TestCase):
    def test_two_actual_views_and_interface_index_match(self):
        from types import SimpleNamespace
        b=SimpleNamespace(prop=lambda obj,iface,key: {"Interface":"wlanfixture","HwAddress":"02:00:00:00:00:02"}[key])
        with patch.object(n.socket,"if_nametoindex",return_value=1),patch.object(n.Path,"read_text",return_value="02:00:00:00:00:02"):
            self.assertEqual(n._local_station_mac(b,"dev"),("wlanfixture",1,"02:00:00:00:00:02"))
        with patch.object(n.socket,"if_nametoindex",return_value=1),patch.object(n.Path,"read_text",return_value="02:00:00:00:00:03"),self.assertRaises(n.Refused) as e:
            n._local_station_mac(b,"dev")
        self.assertEqual(e.exception.code,"LocalMacMismatch")
