"""Real grant helper/cache, entropy, session bus and scheduler, no Shell UI."""
import os,sys,subprocess,tempfile,time,json
from pathlib import Path
from gi.repository import Gio,GLib
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"integrations/native-host")]
from liquid_island.bridge_policy import BridgeGrantStore
from transport import ReadOnlyClient,BUS,PATH,IFACE

def call(bus,method):
    return json.loads(bus.call_sync(BUS,PATH,IFACE,method,None,GLib.VariantType.new("(s)"),
        Gio.DBusCallFlags.NO_AUTO_START,1000,None).unpack()[0])
def wait(predicate):
    for _ in range(100):
        try:
            v=predicate()
            if v:return v
        except GLib.Error:pass
        time.sleep(.05)
    raise AssertionError("shadow readiness/cleanup timeout")

with tempfile.TemporaryDirectory() as d:
    root=Path(d)/"liquid-shell/bridge-grants/v1"
    store=BridgeGrantStore(root)
    # Start before any grant directory exists. Event-driven recovery on creation.
    server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/lb_shadow_fixture.js"),
        str(ROOT/"integrations/native-host/grant_snapshot.py"),str(root)],env=dict(os.environ,XDG_CONFIG_HOME=d))
    bus=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
    client=None
    try:
        wait(lambda:not call(bus,"GetBridgeStatus")["enabled"])
        a=store.issue_local("browser.chrome",["downloads.read"],confirmed=True)
        grant=store.authorize(a["profileRef"],"browser.chrome",a["generation"],"downloads.read")
        wait(lambda:call(bus,"GetBridgeStatus")["enabled"])
        client=ReadOnlyClient(bus,grant)
        client.connect()
        reply=client.submit(dict(activityId="d.8.1797379200000",seq=1,state="running",error=None,
            progress=dict(unit="bytes",done=5,total=10,ratePerSec=None,rateSource=None,etaMs=None,etaSource=None)))
        assert reply["accepted"]
        assert call(bus,"GetBridgeStatus")["active"]==1
        assert call(bus,"ListActivities")==[]
        store.revoke_local(a["profileRef"])
        wait(lambda:call(bus,"GetBridgeStatus")["sessions"]==0 and not call(bus,"GetBridgeStatus")["enabled"])
        print("LB_SHADOW_CHANNEL_OK")
    finally:
        if client:client.close()
        else:bus.close_sync(None)
        server.terminate();server.wait(timeout=5)
