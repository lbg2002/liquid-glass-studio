"""Real isolated session bus: HMAC, owner binding, replay, TTL and privacy."""
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from gi.repository import Gio, GLib
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island.bridge_protocol import proof,equal
BUS="io.github.lbg2002.LiquidShell"
PATH="/io/github/lbg2002/LiquidShell/Island"
IFACE=BUS+".Island"
KEY="ab"*32
PROFILE="01"*16

def conn():
    return Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)

def call(c,method,args=(),sig="()",dest=BUS):
    return json.loads(c.call_sync(dest,PATH,IFACE,method,GLib.Variant(sig,args),
        GLib.VariantType.new("(s)"),Gio.DBusCallFlags.NO_AUTO_START,2000,None).unpack()[0])

def req(c,op,dest=BUS,**fields):
    q=dict(v=1,op=op,requestId=secrets.token_hex(16),**fields)
    return call(c,"BridgeRequest",(json.dumps(q),),"(s)",dest)

def runloop(ms):
    loop=GLib.MainLoop()
    GLib.timeout_add(ms,lambda:(loop.quit(),False)[1]);loop.run()

server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/lb_bus_fixture.js")])
a,b=conn(),conn()
try:
    for _ in range(50):
        try:
            api=call(a,"GetApiInfo");break
        except GLib.Error:time.sleep(.05)
    else:raise AssertionError("provider unavailable")
    assert "app-bridge-v1" in api["capabilities"]
    hello=req(a,"hello",adapterId="browser.chrome",profileRef=PROFILE,clientNonce=secrets.token_hex(32))
    assert hello["ok"],hello
    assert hello["clientOwner"]==a.get_unique_name()
    actual_owner=a.call_sync("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus","GetNameOwner",
        GLib.Variant("(s)",(BUS,)),GLib.VariantType.new("(s)"),Gio.DBusCallFlags.NONE,2000,None).unpack()[0]
    assert hello["serverOwner"]==actual_owner
    assert equal(hello["serverProof"],proof(KEY,"server",hello))
    args=dict(challengeId=hello["challengeId"],clientProof=proof(KEY,"client",hello),requestedScopes=["downloads.read","downloads.control"])
    assert req(b,"register",**args)["error"]["code"]=="FORBIDDEN"
    s=req(a,"register",dest=actual_owner,**args);assert s["ok"],s
    assert s["scopes"]==["downloads.read"]
    assert not req(a,"register",**args)["ok"]
    fields=dict(sessionId=s["sessionId"],epoch=s["epoch"],adapterId="browser.chrome",appId="google-chrome.desktop",
        activityId="d.1",generation=1,seq=1,occurredAtMs=0,type="download",state="running",
        title="SYNTHETIC_PRIVATE_MARKER",progress=dict(unit="bytes",done=5,total=10,ratePerSec=None,rateSource=None,etaMs=None,etaSource=None),
        actions=[],window=None,resourceRef=None,error=None,ttlMs=1000)
    assert not req(b,"snapshot",**fields)["ok"]
    assert not req(a,"snapshot",**dict(fields,appId="other.desktop"))["ok"]
    q=dict(v=1,op="snapshot",requestId=secrets.token_hex(16),**fields)
    raw=json.dumps(q)
    first=call(a,"BridgeRequest",(raw,),"(s)",actual_owner);assert first["ok"],first
    assert call(a,"BridgeRequest",(raw,),"(s)")==first
    assert call(a,"BridgeRequest",(json.dumps(dict(q,seq=2)),),"(s)")["error"]["code"]=="CONFLICT"
    assert call(a,"ListActivities")==[]
    assert "SYNTHETIC_PRIVATE_MARKER" not in json.dumps(call(b,"GetBridgeStatus"))
    assert call(a,"GetBridgeStatus")["active"]==1
    end=req(a,"end",**dict(fields,seq=2,state="completed"));assert end["ok"],end
    assert req(a,"snapshot",**dict(fields,seq=3))["error"]["code"]=="STALE"
    seen=[];foreign=[]
    for c,events in ((a,seen),(b,foreign)):
        c.signal_subscribe(actual_owner,IFACE,"BridgeEvent",PATH,None,Gio.DBusSignalFlags.NONE,
            lambda *args,e=events:e.append(json.loads(args[5].unpack()[0])))
    runloop(2400)
    assert len(seen)==1 and seen[0]["type"]=="revoked",seen
    assert foreign==[],foreign
    assert call(b,"GetBridgeStatus")["sessions"]==0
    assert not req(a,"snapshot",**fields)["ok"]
    # Wrong proof consumes the challenge; no new session created.
    h=req(a,"hello",adapterId="browser.chrome",profileRef=PROFILE,clientNonce=secrets.token_hex(32))
    assert h["ok"],h
    assert not req(a,"register",challengeId=h["challengeId"],clientProof="00"*32,requestedScopes=["downloads.read"])["ok"]
    assert not req(a,"register",challengeId=h["challengeId"],clientProof=proof(KEY,"client",h),requestedScopes=["downloads.read"])["ok"]
    assert call(b,"GetBridgeStatus")["challenges"]==0
    print("LB_ISOLATED_BUS_OK")
finally:
    a.close_sync(None);b.close_sync(None)
    server.terminate();server.wait(timeout=5)
