"""Private fake wpa_supplicant D-Bus + anonymous synthetic IE/protocol tests."""
import importlib.util
from pathlib import Path
import threading
import time
import unittest
spec=importlib.util.spec_from_file_location("join",Path(__file__).with_name("p2p_group_client.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

PARENT=m.BASE+"/Interfaces/0";GI=m.BASE+"/Interfaces/1";GROUP=GI+"/Groups/xy"
PERSIST=PARENT+"/PersistentGroups/7";BSS=PARENT+"/BSSs/8"
GO=bytes.fromhex("021122334455");BSSID=bytes.fromhex("0266778899aa")
SSID=b"DIRECT-xyfixture";PASS="fixture-password";FREQ=5180

def attr(k,v):return bytes([k])+len(v).to_bytes(2,"little")+v
def vendor(data):
    body=bytes.fromhex("506f9a09")+data
    return bytes([221,len(body)])+body
IE=vendor(attr(2,b"\x00\x01")+attr(3,GO)+attr(15,GO+SSID))

class Lease:
    def __init__(self):self.live=True;self.destroyed=False
    def valid(self):return self.live
    def owns_group(self,path):return self.live and path==GI
    def destroy(self):self.live=False;self.destroyed=True;return True

class Unit(unittest.TestCase):
    def test_ie_distinguishes_device_and_bssid(self):
        self.assertTrue(m.p2p_owner_evidence(IE,GO,SSID))
        self.assertFalse(m.p2p_owner_evidence(IE,BSSID,SSID))
        self.assertFalse(m.p2p_owner_evidence(IE,GO,b"DIRECT-xywrong"))
        for bad in [b"",IE[:-1],vendor(attr(2,b"\x00\x00")+attr(3,GO)),vendor(attr(2,b"\x00\x01")+attr(3,GO)+attr(3,GO))]:
            self.assertFalse(m.p2p_owner_evidence(bad,GO,SSID))
        data=attr(2,b"\x00\x01")+attr(3,GO)
        self.assertTrue(m.p2p_owner_evidence(vendor(data[:3])+vendor(data[3:]),GO,SSID))
    def test_psk_and_paths(self):
        import hashlib
        self.assertEqual(m.derive_psk(SSID,PASS),hashlib.pbkdf2_hmac("sha1",PASS.encode(),SSID,4096,32))
        self.assertEqual(m.derive_psk(SSID,"ab"*32),bytes([0xab])*32)
        self.assertTrue(m.exact_group(GROUP,GI,SSID))
        self.assertFalse(m.exact_group(GI+"/Groups/01",GI,SSID))
        self.assertFalse(m.exact_group(PARENT+"/Groups/xy",GI,SSID))

class NegativeScope(unittest.TestCase):
    def test_group_role_frequency_daemon_failure_destroy(self):
        class Fake:
            def __init__(self,kind):
                self.lease=Lease();self.owner=":mock";self.kind=kind;self.groups=[];self.calls=[]
            def check(self):m.require(self.lease.valid(),"ExclusiveLeaseLost")
            def variant(self,_t,v):return v
            def props(self,path,iface,key):
                if iface==m.DEVICE and path==PARENT:return {"Role":"device","PersistentGroups":self.groups}[key]
                if iface==m.IFACE:return {"BSSs":[BSS],"State":"completed"}[key]
                if iface==m.BSS:return {"SSID":SSID,"BSSID":BSSID,"Age":0,"Frequency":FREQ,"IEs":IE}[key]
                if iface==m.DEVICE and path==GI:return GROUP
                if iface==m.GROUP:return {"Role":"client","SSID":SSID,"BSSID":BSSID,"Frequency":5200 if self.kind=="frequency" else FREQ}[key]
                raise AssertionError()
            def call(self,path,method,signature,values):
                self.calls.append(method)
                if method=="AddPersistentGroup":
                    self.groups=[PERSIST]
                    if self.kind=="add_error":raise m.Blocked("SupplicantCallFailed")
                    return (PERSIST,)
                if method=="GroupAdd" and self.kind=="group_error":raise m.Blocked("SupplicantCallFailed")
                if method=="RemovePersistentGroup":self.groups=[]
                return ()
            def event(self,*_):
                return {"role":"GO" if self.kind=="role" else "client","interface_object":GI,"group_object":GROUP}
        for kind,reason,calls in [
            ("role","GroupRoleMismatch",["AddPersistentGroup","GroupAdd","Cancel","RemovePersistentGroup"]),
            ("frequency","GroupIdentityMismatch",["AddPersistentGroup","GroupAdd","Disconnect","RemovePersistentGroup"]),
            ("add_error","SupplicantCallFailed",["AddPersistentGroup"]),
            ("group_error","SupplicantCallFailed",["AddPersistentGroup","GroupAdd","Cancel","RemovePersistentGroup"]),
        ]:
            fake=Fake(kind)
            with self.assertRaises(m.Blocked) as e:
                with m.join_known_group(armed=True,wire=fake,parent=PARENT,ssid=SSID,psk=PASS,go_device=GO,frequency=FREQ,deadline=time.monotonic()+5,wait_group=fake.event):self.fail("unexpected lease")
            self.assertEqual(str(e.exception),reason)
            self.assertTrue(fake.lease.destroyed)
            self.assertEqual(fake.calls,calls)
class MockWire(unittest.TestCase):
    def test_real_dbus_group_join_wire(self):
        from gi.repository import Gio,GLib
        V=GLib.Variant
        tb=Gio.TestDBus.new(Gio.TestDBusFlags.NONE);tb.up()
        address=tb.get_bus_address()
        def bus():return Gio.DBusConnection.new_for_address_sync(address,Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        service,client=bus(),bus()
        state={"groups":[],"calls":[],"failure":None}
        context=GLib.MainContext.new();ready=threading.Event();stop=threading.Event()
        xml=f"""<node>
          <interface name="{m.DEVICE}">
           <method name="AddPersistentGroup"><arg type="a{{sv}}" direction="in"/><arg type="o" direction="out"/></method>
           <method name="GroupAdd"><arg type="a{{sv}}" direction="in"/></method>
           <method name="RemovePersistentGroup"><arg type="o" direction="in"/></method>
           <method name="Disconnect"/><method name="Cancel"/>
           <property name="Role" type="s" access="read"/><property name="PersistentGroups" type="ao" access="read"/>
           <property name="Group" type="o" access="read"/>
           <signal name="GroupStarted"><arg type="a{{sv}}"/></signal>
          </interface>
          <interface name="{m.IFACE}">
           <property name="BSSs" type="ao" access="read"/><property name="State" type="s" access="read"/>
          </interface>
          <interface name="{m.BSS}">
           <property name="SSID" type="ay" access="read"/><property name="BSSID" type="ay" access="read"/>
           <property name="Age" type="u" access="read"/><property name="Frequency" type="q" access="read"/>
           <property name="IEs" type="ay" access="read"/>
          </interface>
          <interface name="{m.GROUP}">
           <property name="SSID" type="ay" access="read"/><property name="BSSID" type="ay" access="read"/>
           <property name="Frequency" type="q" access="read"/><property name="Role" type="s" access="read"/>
          </interface>
        </node>"""
        def worker():
            context.push_thread_default()
            node=Gio.DBusNodeInfo.new_for_xml(xml)
            def props(_conn,_sender,path,iface,key):
                if path==PARENT and iface==m.DEVICE:return {
                    "Role":V("s","device"),"PersistentGroups":V("ao",state["groups"]),"Group":V("o","/")}[key]
                if path==GI and iface==m.DEVICE:return {"Role":V("s","client"),"PersistentGroups":V("ao",[]),"Group":V("o",GROUP)}[key]
                if iface==m.IFACE:return {"BSSs":V("ao",[BSS]),"State":V("s","completed")}[key]
                if iface==m.BSS:return {"SSID":V("ay",SSID),"BSSID":V("ay",BSSID),"Age":V("u",0),"Frequency":V("q",FREQ),"IEs":V("ay",IE)}[key]
                return {"SSID":V("ay",SSID),"BSSID":V("ay",BSSID),"Frequency":V("q",FREQ),"Role":V("s","client")}[key]
            def method(_conn,sender,path,iface,method,params,inv):
                try:
                    assert sender==client.get_unique_name()
                    state["calls"].append(method)
                    if method=="AddPersistentGroup":
                        assert path==PARENT;d=params.unpack()[0]
                        assert d["bssid"]==m.mac_text(GO) and bytes(d["ssid"])==SSID
                        assert bytes(d["psk"])==m.derive_psk(SSID,PASS) and d["mode"]==0
                        assert d["key_mgmt"]=="WPA-PSK" and d["proto"]=="RSN"
                        state["groups"]=[PERSIST]
                        inv.return_value(V("(o)",(PERSIST,)))
                    elif method=="GroupAdd":
                        d=params.unpack()[0]
                        assert d=={"persistent":False,"persistent_group_object":PERSIST,"go_bssid":m.mac_text(BSSID),"frequency":FREQ,"retry_limit":1,"allow_6ghz":False}
                        service.emit_signal(None,PARENT,m.DEVICE,"GroupStarted",V("(a{sv})",({"role":V("s","client"),"interface_object":V("o",GI),"group_object":V("o",GROUP)},)))
                        inv.return_value(V("()",()))
                    elif method=="Disconnect":
                        assert path==GI;inv.return_value(V("()",()))
                    elif method=="RemovePersistentGroup":
                        assert params.unpack()==(PERSIST,);state["groups"]=[]
                        inv.return_value(V("()",()))
                    else:raise AssertionError()
                except Exception:
                    state["failure"]="FakeWireRejected"
                    inv.return_dbus_error(m.BUS+".Failed","fixed error")
            regs=[]
            for path,iface in [(PARENT,m.DEVICE),(PARENT,m.IFACE),(GI,m.DEVICE),(GI,m.IFACE),(GROUP,m.GROUP),(BSS,m.BSS)]:
                regs.append(service.register_object(path,node.lookup_interface(iface),method,props,None))
            service.call_sync(m.DBUS,m.DBUS_PATH,m.DBUS,"RequestName",V("(su)",(m.BUS,0)),None,Gio.DBusCallFlags.NO_AUTO_START,2000,None)
            ready.set()
            while not stop.is_set():context.iteration(True)
            for r in regs:service.unregister_object(r)
            context.pop_thread_default()
        thread=threading.Thread(target=worker,daemon=True);thread.start()
        self.assertTrue(ready.wait(4))
        lease=Lease();wire=m.Wire(client,service.get_unique_name(),lease)
        try:
            with m.join_known_group(armed=True,wire=wire,parent=PARENT,ssid=SSID,psk=PASS,go_device=GO,frequency=FREQ,deadline=time.monotonic()+5) as iface:
                self.assertEqual(iface,GI)
            self.assertTrue(lease.destroyed)
            self.assertEqual(state["calls"],["AddPersistentGroup","GroupAdd","Disconnect","RemovePersistentGroup"])
            self.assertIsNone(state["failure"])
            self.assertEqual(state["groups"],[])
        finally:
            stop.set();context.wakeup();thread.join(3)
            for conn in (client,service):conn.close_sync(None)
            tb.down()
if __name__=="__main__":unittest.main()
