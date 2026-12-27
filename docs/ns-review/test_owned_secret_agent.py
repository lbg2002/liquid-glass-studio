"""Synthetic policy and private mock D-Bus only. Never connects system NM."""
import importlib.util
from pathlib import Path
import os
import threading
import time
import unittest
import uuid

s=importlib.util.spec_from_file_location("agent",Path(__file__).with_name("owned_secret_agent.py"))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
IDENT=str(uuid.uuid4())
SSID=b"DIRECT-fixture"
BSSID=bytes([2,1,2,3,4,5])
PSK="fixture-only-password"
PATH="/org/freedesktop/NetworkManager/Settings/42"
def policy():
    return m.Policy(armed=True,owner=":test.1",ident=IDENT,ssid=SSID,bssid=BSSID,psk=PSK,deadline=time.monotonic()+30)
def args():
    return dict(sender=":test.1",ident=IDENT,path=PATH,setting=m.SEC,hints=["psk"],flags=5,ssid=SSID,
                bssid=BSSID,keymgmt="wpa-psk",secret_flags=3,profile_type=m.WIFI,autoconnect=False,has_secret=False,rsn=["rsn"])
class PolicyTests(unittest.TestCase):
    def test_once_and_foreign_requests(self):
        p=policy()
        for kw,code in [({"sender":":evil.1"},"PermissionDenied"),({"ident":str(uuid.uuid4())},"NoSecrets")]:
            with self.assertRaises(m.AgentFailure) as e:p.select(**(args()|kw))
            self.assertEqual(e.exception.code,code)
        self.assertEqual(p.select(**args()),PSK)
        self.assertTrue(p.served)
        self.assertFalse(p._secret)
        with self.assertRaises(m.AgentFailure) as e:p.select(**args())
        self.assertEqual(e.exception.code,"UserCanceled")
    def test_all_own_mismatches_abort(self):
        for kw in [dict(setting="vpn"),dict(flags=7),dict(flags=0),dict(hints=["password"]),dict(ssid=b"other"),
                   dict(bssid=bytes(6)),dict(secret_flags=0),dict(keymgmt="none"),dict(autoconnect=True),
                   dict(has_secret=True),dict(rsn=[]),dict(path="/wrong")]:
            p=policy()
            with self.assertRaises(m.AgentFailure) as e:p.select(**(args()|kw))
            self.assertEqual(e.exception.code,"UserCanceled")
            self.assertFalse(p._secret)
            self.assertTrue(p.revoked)
    def test_exact_local_status_mac_and_fixed_diagnostics(self):
        local="02:c1:22:33:44:55"
        def armed():
            return m.Policy(armed=True,owner=":test.1",ident=IDENT,ssid=SSID,bssid=BSSID,psk=PSK,deadline=time.monotonic()+30,local_mac=local)
        for supplied in [None,"random","02:c1:22:33:44:56","02:00:00:00:00:00"]:
            p=armed()
            with self.assertRaises(m.AgentFailure):p.select(**(args()|dict(assigned_mac=supplied)))
            self.assertEqual(p.diagnostics(),("Rejected","AssignedMacMismatch",False))
        p=armed()
        self.assertEqual(p.select(**(args()|dict(assigned_mac=local.upper()))),PSK)
        self.assertEqual(p.diagnostics(),("Requested","None",False))
        p.response_sent()
        self.assertEqual(p.diagnostics(),("ReplySent","None",False))
        for flags,reason in [(7,"RequestNew"),(13,"WpsRequest"),(4,"UserOnlyRequest"),(1,"InteractionOnlyRequest")]:
            p=policy()
            with self.assertRaises(m.AgentFailure):p.select(**(args()|dict(flags=flags)))
            self.assertEqual(p.diagnostics(),("Rejected",reason,False))
    def test_final_path_cancel_and_save(self):
        p=policy()
        p.discard(":test.1",IDENT,PATH)
        self.assertFalse(p.revoked)
        self.assertEqual(p.select(**args()),PSK)
        p.confirm_path(PATH)
        p.cancel(":test.1",PATH,m.SEC)
        self.assertTrue(p.revoked)
        p=policy();p.confirm_path(PATH)
        with self.assertRaises(m.AgentFailure):p.confirm_path("/org/freedesktop/NetworkManager/Settings/43")
        self.assertTrue(p.revoked)
        p=policy()
        with self.assertRaises(m.AgentFailure):p.discard(":test.1",str(uuid.uuid4()),PATH)
        self.assertFalse(p.revoked)

class PrivateBusTest(unittest.TestCase):
    def test_real_gdbus_methods_on_fake_bus(self):
        from gi.repository import Gio,GLib
        tb=Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        tb.up()
        address=tb.get_bus_address()
        def connect():
            return Gio.DBusConnection.new_for_address_sync(address,Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|
                Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        f=connect();c=connect();outsider=connect()
        context=GLib.MainContext.new();stop=threading.Event();ready=threading.Event();calls=[]
        def call(conn,owner,path,interface,method,p):
            return conn.call_sync(owner,path,interface,method,p,None,Gio.DBusCallFlags.NO_AUTO_START,3000,None)
        def fake_worker():
            context.push_thread_default()
            node=Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.freedesktop.NetworkManager.AgentManager">
            <method name="RegisterWithCapabilities"><arg type="s" direction="in"/><arg type="u" direction="in"/></method>
            <method name="Unregister"/></interface></node>""")
            def method(_conn,sender,_path,_iface,method,params,inv):
                calls.append((sender,method))
                inv.return_value(GLib.Variant("()",()))
            rid=f.register_object(m.MANAGER_PATH,node.interfaces[0],method,None,None)
            call(f,m.DBUS,m.DBUS_PATH,m.DBUS,"RequestName",GLib.Variant("(su)",(m.NM,0)))
            ready.set()
            while not stop.is_set():context.iteration(True)
            f.unregister_object(rid);context.pop_thread_default()
        ft=threading.Thread(target=fake_worker,daemon=True);ft.start()
        self.assertTrue(ready.wait(5))
        class Bus:
            G=GLib;gio=Gio;b=c;owner=f.get_unique_name()
            def call(self,path,iface,method,params):return call(c,self.owner,path,iface,method,params).unpack()
        bus=Bus()
        agent=m.SecretAgent(bus,armed=True,ident=IDENT,ssid=SSID,bssid=BSSID,psk=PSK,deadline=time.monotonic()+30,expected_nm_uid=os.getuid(),local_mac="02:c1:22:33:44:55")
        def settings(ident=IDENT):
            V=GLib.Variant
            return {"connection":{"uuid":V("s",ident),"type":V("s",m.WIFI),"autoconnect":V("b",False)},
                    m.WIFI:{"ssid":V("ay",SSID),"bssid":V("ay",BSSID),"assigned-mac-address":V("s","02:C1:22:33:44:55")},
                    m.SEC:{"key-mgmt":V("s","wpa-psk"),"psk-flags":V("u",3),"proto":V("as",["rsn"])}}
        def get(conn,ident=IDENT,flags=5):
            return call(conn,c.get_unique_name(),m.AGENT_PATH,m.AGENT,"GetSecrets",
                GLib.Variant("(a{sa{sv}}osasu)",(settings(ident),PATH,m.SEC,["psk"],flags))).unpack()
        try:
            agent.start()
            self.assertEqual(calls,[(c.get_unique_name(),"RegisterWithCapabilities")])
            with self.assertRaises(GLib.Error) as e:get(outsider)
            self.assertIn("PermissionDenied",Gio.DBusError.get_remote_error(e.exception))
            with self.assertRaises(GLib.Error) as e:get(f,str(uuid.uuid4()))
            self.assertIn("NoSecrets",Gio.DBusError.get_remote_error(e.exception))
            # Initial save dispatch for our own profile just acknowledges discard.
            call(f,c.get_unique_name(),m.AGENT_PATH,m.AGENT,"SaveSecrets",GLib.Variant("(a{sa{sv}}o)",(settings(),PATH)))
            self.assertEqual(get(f),({m.SEC:{"psk":PSK}},))
            agent.confirm_profile(PATH)
            self.assertTrue(agent.served_once())
            self.assertEqual(agent.diagnostics(),("ReplySent","None",True))
            with self.assertRaises(GLib.Error) as e:get(f)
            self.assertIn("UserCanceled",Gio.DBusError.get_remote_error(e.exception))
            call(f,c.get_unique_name(),m.AGENT_PATH,m.AGENT,"DeleteSecrets",GLib.Variant("(a{sa{sv}}o)",(settings(),PATH)))
            self.assertTrue(agent.close())
            self.assertEqual(calls[-1],(c.get_unique_name(),"Unregister"))
            # A rollback failure may close the private connection first.
            # AgentManager automatically loses that registration; no new owner
            # can be called by agent.close() and worker must exit.
            agent2=m.SecretAgent(bus,armed=True,ident=IDENT,ssid=SSID,bssid=BSSID,psk=PSK,deadline=time.monotonic()+30,expected_nm_uid=os.getuid())
            agent2.start()
            c.close_sync(None)
            self.assertTrue(agent2.close())
            # Replacement of the well-known name while the old process still
            # lives cannot authorize the new daemon. Cleanup remains explicitly
            # unverified until the owned bus is closed; no PSK given.
            c2=connect()
            class Bus2:
                G=GLib;gio=Gio;b=c2;owner=f.get_unique_name()
                def call(self,path,iface,method,params):return call(c2,self.owner,path,iface,method,params).unpack()
            agent3=m.SecretAgent(Bus2(),armed=True,ident=IDENT,ssid=SSID,bssid=BSSID,psk=PSK,deadline=time.monotonic()+30,expected_nm_uid=os.getuid())
            try:
                agent3.start()
                call(f,m.DBUS,m.DBUS_PATH,m.DBUS,"ReleaseName",GLib.Variant("(s)",(m.NM,)))
                call(outsider,m.DBUS,m.DBUS_PATH,m.DBUS,"RequestName",GLib.Variant("(su)",(m.NM,0)))
                agent3.thread.join(3)
                self.assertFalse(agent3.thread.is_alive())
                self.assertFalse(agent3.served_once())
                self.assertFalse(agent3.policy._secret)
                self.assertFalse(agent3.close())
            finally:
                c2.close_sync(None)
        finally:
            agent.close()
            stop.set();context.wakeup();ft.join(4)
            for conn in (outsider,c,f):
                if not conn.is_closed():conn.close_sync(None)
            tb.down()
if __name__=="__main__":unittest.main()
