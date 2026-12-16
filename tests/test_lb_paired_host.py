import json,os,select,sys,tempfile,subprocess,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"integrations/native-host")]
from liquid_island.browser_pairing import BrowserPairing
from liquid_island.bridge_policy import BridgeGrantStore
from test_lb_host_runtime import send,receive,update,ORIGIN
from transport import Gio,GLib,BUS

class PairedHostTests(unittest.TestCase):
    def test_pair_then_authenticated_progress(self):
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,XDG_CONFIG_HOME=d)
            store=BridgeGrantStore(Path(d)/"liquid-shell/bridge-grants/v1")
            pairing=BrowserPairing(Path(d)/"liquid-shell/browser-pairing/v1",store)
            code=pairing.begin_local("browser.chrome",ORIGIN,confirmed=True)["code"]
            procs=[]
            def start():
                p=subprocess.Popen([sys.executable,str(ROOT/"tests/lb_paired_host_fixture.py"),ORIGIN],
                    env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
                procs.append(p);return p
            server=None
            try:
                p=start();send(p,{"v":1,"op":"pair","code":code});reply=receive(p)
                self.assertEqual(reply["op"],"paired");self.assertEqual(p.wait(timeout=5),0)
                token=reply["token"];g=pairing.authorize("browser.chrome",ORIGIN,token)
                p=start();send(p,{"v":1,"op":"pair","code":code})
                self.assertEqual(receive(p)["code"],"FORBIDDEN");self.assertEqual(p.wait(timeout=5),1)
                p=start();send(p,{"v":1,"op":"connect","token":"00"*32})
                self.assertEqual(receive(p)["code"],"FORBIDDEN");self.assertEqual(p.wait(timeout=5),1)
                grant_path=store.root/(g["profileRef"]+".json")
                server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/lb_bus_fixture.js"),str(grant_path),"power"])
                bus=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
                    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
                try:
                    for _ in range(100):
                        try:
                            bus.call_sync("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus","GetNameOwner",
                                GLib.Variant("(s)",(BUS,)),None,Gio.DBusCallFlags.NO_AUTO_START,1000,None);break
                        except GLib.Error:time.sleep(.05)
                    else:self.fail("fixture unavailable")
                finally:bus.close_sync(None)
                p=start();send(p,{"v":1,"op":"connect","token":token});self.assertEqual(receive(p)["op"],"connected")
                send(p,update(1,"running"));self.assertEqual(receive(p)["seq"],1)
                send(p,update(2,"completed"));self.assertEqual(receive(p)["seq"],2)
                self.assertEqual(p.wait(timeout=6),0)
                p=start();send(p,{"v":1,"op":"connect","token":token,"features":["unknown"]})
                self.assertEqual(receive(p)["code"],"FORBIDDEN")
                self.assertEqual(p.wait(timeout=5),1)
                # Real paired native Host + private D-Bus + GJS, with only the
                # WebExtension API and monotonic clock simulated by Node.
                p=start()
                worker=subprocess.Popen(["node",str(ROOT/"tests/lb_interval_worker.mjs")],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,env=env)
                procs.append(worker)
                def push(value):
                    worker.stdin.write((json.dumps(value)+"\n").encode())
                def exchange(op):
                    self.assertTrue(select.select([worker.stdout],[],[],5)[0],"worker frame timeout")
                    msg=json.loads(worker.stdout.readline())
                    self.assertEqual(msg["op"],op)
                    send(p,msg)
                    push(receive(p))
                push({"token":token})
                exchange("connect")
                exchange("snapshot")
                exchange("snapshot")
                # Neither task is advancing; no progress ACK can carry the change.
                event=receive(p)
                self.assertEqual(event,{"v":1,"op":"interval","minIntervalMs":2000})
                push(event)
                exchange("snapshot")
                exchange("snapshot")
                self.assertEqual(worker.wait(timeout=5),0)
                self.assertEqual(p.wait(timeout=6),0)
                print("LB_PAIRED_INTERVAL_WORKER_OK")
                pairing.revoke_local(token,confirmed=True)
                p=start();send(p,{"v":1,"op":"connect","token":token})
                self.assertEqual(receive(p)["code"],"FORBIDDEN");self.assertEqual(p.wait(timeout=5),1)
            finally:
                for p in procs:
                    if p.poll() is None:p.kill();p.wait(timeout=5)
                    p.stdin.close();p.stdout.close()
                if server is not None:server.terminate();server.wait(timeout=5)
if __name__=="__main__":unittest.main()
