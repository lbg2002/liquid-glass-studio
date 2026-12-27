"""Actual GDBus methods on isolated temporary Gio.TestDBus, synthetic only."""
import base64
import json
import os
import subprocess
import threading
import time
import unittest
from gi.repository import Gio,GLib
import outbound_gatt_mock as m

D='/org/bluez/hci0/dev_12_34_56_78_9A_BC'; S=D+'/service001'; R=S+'/char002'; W=S+'/char003'
class Fixture(unittest.TestCase):
    def test_private_bus_reference_encoder_read_write_and_reject(self):
        codec=os.environ.get('NS01_OUTBOUND_FIXTURE_BIN')
        if not codec:self.skipTest('explicit offline synthetic Rust fixture binary required')
        private=subprocess.run(['/usr/bin/openssl','ecparam','-name','prime256v1','-genkey','-noout'],check=True,capture_output=True).stdout
        public=subprocess.run(['/usr/bin/openssl','pkey','-pubout','-outform','DER'],input=private,check=True,capture_output=True).stdout
        private=None
        valid=json.dumps({'state':0,'key':base64.b64encode(public).decode(),'mac':'12:34:56:78:9a:bc','catShare':1}).encode()
        tb=Gio.TestDBus.new(Gio.TestDBusFlags.NONE);tb.up();g=Gio;v=GLib
        fake=g.DBusConnection.new_for_address_sync(tb.get_bus_address(),g.DBusConnectionFlags.AUTHENTICATION_CLIENT|g.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        ctx=v.MainContext.new();stop=threading.Event();ready=threading.Event();calls=[];writes=[];status=[valid];duplicate=[False]
        def props():
            V=v.Variant
            dev={'Paired':V('b',True),'Connected':V('b',True),'ServicesResolved':V('b',True),'Blocked':V('b',False)}
            svc={'Device':V('o',D),'UUID':V('s',m.S),'Primary':V('b',True)}
            def attr(u,flag):return {'Service':V('o',S),'UUID':V('s',u),'Flags':V('as',[flag])}
            x={D:{m.DEVICE:dev},S:{m.SERVICE:svc},R:{m.CHAR:attr(m.STATUS,'read')},W:{m.CHAR:attr(m.P2P,'write')}}
            if duplicate[0]:x[S+'/char004']={m.CHAR:attr(m.P2P,'write')}
            return x
        def worker():
            ctx.push_thread_default()
            node=g.DBusNodeInfo.new_for_xml('''<node><interface name="org.freedesktop.DBus.ObjectManager"><method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method></interface><interface name="org.bluez.GattCharacteristic1"><method name="ReadValue"><arg type="a{sv}" direction="in"/><arg type="ay" direction="out"/></method><method name="WriteValue"><arg type="ay" direction="in"/><arg type="a{sv}" direction="in"/></method></interface></node>''')
            def method(_c,sender,path,iface,method,params,inv):
                calls.append((path,method))
                if method=='GetManagedObjects':inv.return_value(v.Variant('(a{oa{sa{sv}}})',(props(),)))
                elif path==R and method=='ReadValue':inv.return_value(v.Variant('(ay)',(list(status[0]),)))
                elif path==W and method=='WriteValue':
                    raw,options=params.unpack();writes.append((bytes(raw),options));inv.return_value(v.Variant('()',()))
                else:inv.return_dbus_error('org.bluez.Error.NotSupported','synthetic')
            ids=[fake.register_object('/',node.interfaces[0],method,None,None),fake.register_object(R,node.interfaces[1],method,None,None),fake.register_object(W,node.interfaces[1],method,None,None)]
            fake.call_sync(m.DBUS,m.ROOT,m.DBUS,'RequestName',v.Variant('(su)',(m.BLUEZ,0)),None,g.DBusCallFlags.NO_AUTO_START,2000,None)
            ready.set()
            while not stop.is_set():ctx.iteration(True)
            for i in ids:fake.unregister_object(i)
            ctx.pop_thread_default()
        t=threading.Thread(target=worker,daemon=True);t.start();self.assertTrue(ready.wait(4))
        def encode(raw):
            result=subprocess.run([codec,'--explicit-synthetic-fixture-only'],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=3,check=True)
            return bytearray(result.stdout)
        def trial(link=lambda *_:True,go=lambda:True):return m.MockOutbound(tb,armed=True,device=D,approved_local_owner=True,authorized_reference=True,link_guard=link,go_guard=go,deadline=time.monotonic()+15)
        try:
            a=trial()
            try:self.assertTrue(a.run(encode));self.assertRaises(m.Blocked,a.run,encode)
            finally:a.close()
            self.assertEqual(len(writes),1);raw,opts=writes[0];self.assertEqual(opts,{'offset':0,'type':'request'});obj=json.loads(raw);self.assertEqual(set(obj),{'id','ssid','psk','mac','port','key'});self.assertNotIn(b'synthetic-password',raw)
            # No selected-link proof => never even read STATUS.
            n=len([x for x in calls if x[1]=='ReadValue']);a=trial(link=lambda *_:False)
            try:self.assertRaises(m.Blocked,a.run,encode)
            finally:a.close()
            self.assertEqual(len([x for x in calls if x[1]=='ReadValue']),n)
            # Ambiguous characteristic, unknown/empty status, owner/group loss before write.
            duplicate[0]=True;a=trial()
            try:self.assertRaises(m.Blocked,a.run,encode)
            finally:a.close()
            duplicate[0]=False;status[0]=b'{"state":0,"key":"","mac":"12:34:56:78:9a:bc","freq":2412}';a=trial()
            try:self.assertRaises(m.Blocked,a.run,encode)
            finally:a.close()
            status[0]=valid;go=[True];a=trial(go=lambda:go[0]);
            def lose(raw):go[0]=False;return encode(raw)
            try:self.assertRaises(m.Blocked,a.run,lose)
            finally:a.close()
            a=trial()
            def lost_owner(raw):
                fake.call_sync(m.DBUS,m.ROOT,m.DBUS,'ReleaseName',v.Variant('(s)',(m.BLUEZ,)),None,g.DBusCallFlags.NO_AUTO_START,2000,None)
                return encode(raw)
            try:self.assertRaises(m.Blocked,a.run,lost_owner)
            finally:a.close()
            self.assertEqual(len(writes),1)
        finally:
            stop.set();ctx.wakeup();t.join(3);fake.close_sync(None);tb.down()
if __name__=='__main__':unittest.main()
