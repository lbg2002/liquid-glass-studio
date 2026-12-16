import io,json,os,sys,subprocess,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"integrations/native-host")]
from transport import *
from types import SimpleNamespace
from runtime import HostRuntime
class Fragment(io.BytesIO):
    def read(self,n=-1):return super().read(min(n,2))
class ShortWriter(io.BytesIO):
    def write(self,b):return super().write(b[:3])
class HostTests(unittest.TestCase):
    def test_frames(self):
        out=ShortWriter()
        write_frame(out,{"name":"中文"})
        write_frame(out,{"done":True})
        f=Fragment(out.getvalue())
        self.assertEqual(read_frame(f),{"name":"中文"})
        self.assertEqual(read_frame(f),{"done":True})
        self.assertIsNone(read_frame(f))
        for raw in (b"\x01",HEADER.pack(3)+b"{}",HEADER.pack(MAX_FRAME+1),HEADER.pack(0)):
            with self.assertRaises(TransportError):read_frame(io.BytesIO(raw))
        for raw in (b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":1e999}',b'{"a":"\xff"}',b'{"__proto__":{}}',b'{"a":[[[[[[[[0]]]]]]]]}'):
            with self.assertRaises(TransportError):decode(raw)
        origin="chrome-extension://"+"a"*32+"/"
        self.assertTrue(origin_allowed([origin],origin))
        self.assertFalse(origin_allowed([origin,"extra"],origin))
        self.assertFalse(origin_allowed(["https://example.invalid/"],origin))
    def test_directed_interval_only(self):
        client=SimpleNamespace(owner=":1.5",session={"sessionId":"ab"*16,"epoch":1},features=[])
        host=HostRuntime(client)
        out=[]
        host.connected=True
        host._send=out.append
        event=dict(v=1,type="interval",minIntervalMs=2000,**client.session)
        def emit(sender=client.owner,**change):
            params=GLib.Variant("(s)",(json.dumps({**event,**change}),))
            host._bridge_event(None,sender,PATH,IFACE,"BridgeEvent",params)
        emit()
        client.features=["interval-v1"]
        emit(":1.9");emit(sessionId="ba"*16);emit(epoch=2);emit(epoch=True)
        self.assertEqual(out,[])
        emit()
        self.assertEqual(out,[dict(v=1,op="interval",minIntervalMs=2000)])
        self.assertEqual(host.deadline,0)
        emit(type="revoked")
        self.assertEqual(out[-1],dict(v=1,op="error",code="REVOKED"))
        emit()
        self.assertEqual(len(out),2)

    def test_bus(self):
        server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/lb_bus_fixture.js")])
        bus=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        g=dict(adapterId="browser.chrome",profileRef="01"*16,generation="02"*16,key="ab"*32,scopes=["downloads.read"],expiresAt=int(time.time())+60)
        c=ReadOnlyClient(bus,g)
        try:
            for _ in range(50):
                try:c._resolve();break
                except TransportError:time.sleep(.05)
            else:self.fail("fixture unavailable")
            self.assertEqual(c.connect(),{"minIntervalMs":2000,"maxActive":32})
            progress=dict(unit="bytes",done=5,total=10,ratePerSec=None,rateSource=None,etaMs=None,etaSource=None)
            v=dict(activityId="d.47.1797379200000",seq=1,state="running",progress=progress,error=None)
            self.assertEqual(c.submit(v),{"accepted":True,"seq":1})
            with self.assertRaises(TransportError):c.submit(dict(v,path="/private/file"))
            with self.assertRaises(TransportError):c.submit(dict(v,state="complete"))
            with self.assertRaises(TransportError):c.submit(dict(v,state=[]))
            with self.assertRaises(TransportError):c.submit(dict(v,error={"code":[],"retryable":False}))
            with self.assertRaises(TransportError):c.submit(dict(v,progress=dict(progress,total=4)))
            self.assertEqual(c.submit(dict(v,seq=2,state="completed")),{"accepted":True,"seq":2})
            c.close()
            with self.assertRaises(TransportError):c.submit(v)
            c.close()
        finally:
            c.close();bus.close_sync(None);server.terminate();server.wait(timeout=5)

if __name__=="__main__":unittest.main()
