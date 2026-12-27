"""Private real GDBus fake BlueZ read-only probe. No system bus or device."""
import importlib.util
from pathlib import Path
import json,os,subprocess,threading,unittest
from gi.repository import Gio,GLib
spec=importlib.util.spec_from_file_location('probe',Path(__file__).resolve().parents[2]/'scripts/native-share-receiver-status.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
D='/org/bluez/hci0/dev_12_34_56_78_9A_BC';S=D+'/service001';R=S+'/char002';W=S+'/char003'
class TestProbe(unittest.TestCase):
 def test_private_bus_preexisting_owned_ambiguous_unknown_no_write(self):
    codec=os.environ.get('NS01_RECEIVER_STATUS_BIN')
    if not codec:self.skipTest('explicit offline anonymous classifier binary required')
    classify=m.classifier(codec)
    tb=Gio.TestDBus.new(Gio.TestDBusFlags.NONE);tb.up();g=Gio;v=GLib
    def connect():return g.DBusConnection.new_for_address_sync(tb.get_bus_address(),g.DBusConnectionFlags.AUTHENTICATION_CLIENT|g.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
    fake=connect();ctx=v.MainContext.new();stop=threading.Event();ready=threading.Event();calls=[]
    state={'connected':True,'address_type':'random','trusted':True,'status':b'{"state":0,"key":"","mac":"12:34:56:78:9a:bc"}','fail_connect':False,'duplicate':False}
    def objects():
        V=v.Variant
        dev={'Paired':V('b',True),'Connected':V('b',state['connected']),'ServicesResolved':V('b',state['connected']),'Blocked':V('b',False),'Trusted':V('b',state['trusted']),'AddressType':V('s',state['address_type'])}
        svc={'Device':V('o',D),'UUID':V('s',m.SERVICE),'Primary':V('b',True)}
        def ch(uuid,flag):return {'Service':V('o',S),'UUID':V('s',uuid),'Flags':V('as',[flag])}
        result={D:{m.DEV:dev},S:{m.SVC:svc},R:{m.CHAR:ch(m.STATUS,'read')},W:{m.CHAR:ch(m.P2P,'write')}}
        if state['duplicate']:result[S+'/char004']={m.CHAR:ch(m.STATUS,'read')}
        return result
    def work():
        ctx.push_thread_default();node=g.DBusNodeInfo.new_for_xml('''<node><interface name="org.freedesktop.DBus.ObjectManager"><method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method></interface><interface name="org.bluez.Device1"><method name="Connect"/><method name="Disconnect"/></interface><interface name="org.bluez.GattCharacteristic1"><method name="ReadValue"><arg type="a{sv}" direction="in"/><arg type="ay" direction="out"/></method><method name="WriteValue"><arg type="ay" direction="in"/><arg type="a{sv}" direction="in"/></method></interface></node>''')
        def fn(_c,sender,path,iface,method,params,inv):
            calls.append((path,method))
            if method=='GetManagedObjects':inv.return_value(v.Variant('(a{oa{sa{sv}}})',(objects(),)))
            elif path==D and method=='Connect':
                if state['fail_connect']:state['connected']=True;inv.return_dbus_error('org.bluez.Error.Failed','synthetic ambiguous')
                else:state['connected']=True;inv.return_value(v.Variant('()',()))
            elif path==D and method=='Disconnect':state['connected']=False;inv.return_value(v.Variant('()',()))
            elif path==R and method=='ReadValue':inv.return_value(v.Variant('(ay)',(list(state['status']),)))
            else:inv.return_dbus_error('org.bluez.Error.NotSupported','synthetic')
        ids=[fake.register_object('/',node.interfaces[0],fn,None,None),fake.register_object(D,node.interfaces[1],fn,None,None),fake.register_object(R,node.interfaces[2],fn,None,None),fake.register_object(W,node.interfaces[2],fn,None,None)]
        fake.call_sync(m.DBUS,m.ROOT,m.DBUS,'RequestName',v.Variant('(su)',(m.BLUEZ,0)),None,g.DBusCallFlags.NO_AUTO_START,2000,None);ready.set()
        while not stop.is_set():ctx.iteration(True)
        for i in ids:fake.unregister_object(i)
        ctx.pop_thread_default()
    t=threading.Thread(target=work,daemon=True);t.start();self.assertTrue(ready.wait(4))
    def probe(**kw):
        b=m.Bus(connect(),os.getuid())
        try:return m.probe(b,D,classify,**kw)
        finally:b.close()
    def methods():return [x[1] for x in calls if x[1]!='GetManagedObjects']
    try:
        r=probe(approved=False);self.assertEqual(r['RESULT'],'CONSENT_REQUIRED');self.assertEqual(methods(),[])
        r=probe(approved=True);self.assertEqual(r['CONNECTION'],'PREEXISTING');self.assertEqual(r['CLEANUP'],'NOT_NEEDED');self.assertEqual(r['STATUS_SHAPE'],'EMPTY_OR_ABSENT_KEY');self.assertEqual(r['PUBLIC_KEY_SHAPE'],'EMPTY');self.assertEqual(r['AUTH_LEVEL'],'UNVERIFIED');self.assertEqual(r['OUTBOUND_WRITE'],'BLOCKED');self.assertEqual(methods(),['ReadValue']);self.assertTrue(state['connected'])
        calls.clear();state['connected']=False;r=probe(approved=True,allow_connect=True);self.assertEqual(r['CONNECTION'],'STARTED_BY_PROBE');self.assertEqual(r['CLEANUP'],'VERIFIED');self.assertEqual(methods(),['Connect','ReadValue','Disconnect']);self.assertFalse(state['connected'])
        calls.clear();state['address_type']='public';r=probe(approved=True,allow_connect=True);self.assertEqual(r['RESULT'],'CONNECT_NOT_AUTHORIZED_OR_LE_ONLY_UNVERIFIED');self.assertEqual(methods(),[])
        calls.clear();state['address_type']='random';state['fail_connect']=True;r=probe(approved=True,allow_connect=True);self.assertEqual(r['CLEANUP'],'CONNECTION_OWNERSHIP_UNVERIFIED');self.assertEqual(methods(),['Connect']);self.assertTrue(state['connected']);state['fail_connect']=False
        calls.clear();state['duplicate']=True;r=probe(approved=True);self.assertFalse(r['STATUS_READ']);self.assertEqual(methods(),[]);state['duplicate']=False
        calls.clear();state['status']=b'{"state":0,"key":"unknown","mac":"12:34:56:78:9a:bc","freq":2412}';r=probe(approved=True);self.assertEqual(r['STATUS_SHAPE'],'INVALID_OR_UNKNOWN');self.assertFalse(r['SCHEMA_KNOWN']);self.assertEqual(r['OUTBOUND_WRITE'],'BLOCKED');self.assertEqual(methods(),['ReadValue'])
        self.assertNotIn('WriteValue',methods())
    finally:stop.set();ctx.wakeup();t.join(3);fake.close_sync(None);tb.down()
if __name__=='__main__':unittest.main()
