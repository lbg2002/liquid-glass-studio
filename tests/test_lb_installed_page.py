"""Installed independent page Host -> authenticated local-only view."""
import json,os,select,subprocess,sys,tempfile,time
from pathlib import Path
from gi.repository import Gio,GLib
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"integrations/native-host")]
from liquid_island.browser_components import BrowserComponents
from test_lb_host_runtime import send,receive,ORIGIN
from transport import BUS,PATH,IFACE

def wait(fn):
    for _ in range(100):
        try:
            if fn():return
        except GLib.Error:pass
        time.sleep(.05)
    raise AssertionError("readiness timeout")

with tempfile.TemporaryDirectory() as d:
    config=Path(d);env=dict(os.environ,XDG_CONFIG_HOME=d)
    c=BrowserComponents(config,ROOT)
    dl=c.install("browser.chrome",ORIGIN,confirmed=True,native_verified=True)
    installed=c.install("page.chrome",ORIGIN,confirmed=True,native_verified=True)
    assert dl["manifest"]!=installed["manifest"] and dl["host"]!=installed["host"]
    assert installed["scope"]==["pages.preview"]
    root=config/"liquid-shell/bridge-grants/v1"
    server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/lb_shadow_fixture.js"),
        str(ROOT/"integrations/native-host/grant_snapshot.py"),str(root),"page"],env=env,stdout=subprocess.PIPE,bufsize=0)
    bus=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
    def call(method):
        return json.loads(bus.call_sync(BUS,PATH,IFACE,method,None,GLib.VariantType.new("(s)"),Gio.DBusCallFlags.NO_AUTO_START,1000,None).unpack()[0])
    procs=[];buffer=b""
    def host():
        p=subprocess.Popen([installed["host"],ORIGIN],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0);procs.append(p);return p
    def cards(predicate):
        global buffer
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            while b"\n" in buffer:
                line,buffer=buffer.split(b"\n",1);rows=json.loads(line)
                if predicate(rows):return rows
            if not select.select([server.stdout],[],[],max(0,deadline-time.monotonic()))[0]:break
            buffer+=os.read(server.stdout.fileno(),8192)
        raise AssertionError("page projection missing")
    try:
        wait(lambda:not call("GetBridgeStatus")["enabled"])
        code=c.begin_pairing("page.chrome",confirmed=True)["code"]
        p=host();send(p,{"v":1,"op":"pair","code":code});token=receive(p)["token"];assert p.wait(timeout=5)==0
        wait(lambda:call("GetBridgeStatus")["enabled"])
        p=host();send(p,{"v":1,"op":"connect","token":token});assert receive(p)["op"]=="connected"
        send(p,{"v":1,"op":"page-preview","data":{"title":"Paper","origin":"https://example.org","ttlMs":15000}})
        assert receive(p)["op"]=="page-accepted"
        rows=cards(lambda x:len(x)==1)
        assert rows[0]["title"]=="Paper" and rows[0]["subtitle"]=="https://example.org" and rows[0]["actions"]==[]
        assert call("ListActivities")==[]
        send(p,{"v":1,"op":"close"});assert receive(p)["op"]=="closed";assert p.wait(timeout=5)==0
        cards(lambda x:not x)
        p=host();send(p,{"v":1,"op":"connect","token":token});assert receive(p)["op"]=="connected"
        send(p,{"v":1,"op":"page-preview","data":{"title":"Paper","origin":"https://example.org","ttlMs":15000}})
        assert receive(p)["op"]=="page-accepted";cards(lambda x:len(x)==1)
        c.pairing.revoke_adapter_local("page.chrome",confirmed=True)
        assert receive(p,6)["code"]=="REVOKED";assert p.wait(timeout=5)==1
        cards(lambda x:not x)
        assert c.remove("page.chrome",confirmed=True)
        assert Path(dl["manifest"]).exists()
        print("LB_INSTALLED_PAGE_OK")
    finally:
        for p in procs:
            if p.poll() is None:p.kill();p.wait(timeout=5)
            p.stdin.close();p.stdout.close()
        bus.close_sync(None);server.terminate();server.wait(timeout=5);server.stdout.close()
