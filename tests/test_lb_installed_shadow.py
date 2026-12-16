"""Installed native wrapper + real grant monitor + isolated bus integration.

Uses temporary XDG_CONFIG_HOME, synthetic snapshots and no actual browser.
Never installs into the user's real configuration.
"""
import json
import os
import subprocess
import select
import sys
import tempfile
import time
from pathlib import Path
from gi.repository import Gio,GLib

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"sdk"),str(ROOT/"integrations/native-host")]
from liquid_island.browser_components import BrowserComponents
from test_lb_host_runtime import send,receive,update,ORIGIN
from transport import BUS,PATH,IFACE


def call(bus,method):
    return json.loads(bus.call_sync(BUS,PATH,IFACE,method,None,GLib.VariantType.new("(s)"),
        Gio.DBusCallFlags.NO_AUTO_START,1000,None).unpack()[0])

def wait_cards(server,predicate):
    # Fixture-only pipe. No production D-Bus method for private cards.
    deadline=time.monotonic()+6
    pending=b''
    while time.monotonic()<deadline:
        if not select.select([server.stdout],[],[],max(0,deadline-time.monotonic()))[0]:break
        chunk=os.read(server.stdout.fileno(),8192)
        if not chunk:break
        pending+=chunk
        while b'\n' in pending:
            line,pending=pending.split(b'\n',1)
            rows=json.loads(line)
            if predicate(rows):return rows
    raise AssertionError('local projection missing or not cleared')

def wait(predicate):
    for _ in range(120):
        try:
            if predicate():return
        except GLib.Error:pass
        time.sleep(.05)
    raise AssertionError("installed shadow channel timeout")


match='--match' in sys.argv
with tempfile.TemporaryDirectory() as directory:
    config=Path(directory)
    env=dict(os.environ,XDG_CONFIG_HOME=directory)
    components=BrowserComponents(config,ROOT)
    installed=components.install("browser.chrome",ORIGIN,confirmed=True,native_verified=True)
    root=config/"liquid-shell/bridge-grants/v1"
    extra=[]
    if match:
        downloads=config/'Downloads';downloads.mkdir()
        observed=downloads/'sample.bin';observed.write_bytes(b'12345')
        (config/'user-dirs.dirs').write_text(f'XDG_DOWNLOAD_DIR="{downloads}"\n')
        extra=[str(observed)]
    server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/lb_shadow_fixture.js"),
        str(ROOT/"integrations/native-host/grant_snapshot.py"),str(root),"visible",*extra],env=env,stdout=subprocess.PIPE,bufsize=0)
    bus=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
    procs=[]
    def host():
        p=subprocess.Popen([installed["host"],ORIGIN],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
        procs.append(p);return p
    try:
        wait(lambda:not call(bus,"GetBridgeStatus")["enabled"])
        code=components.begin_pairing("browser.chrome",confirmed=True,match=match)["code"]
        p=host();send(p,{"v":1,"op":"pair","code":code})
        paired=receive(p)
        assert paired["op"]=="paired",paired
        token=paired["token"]
        assert p.wait(timeout=5)==0
        wait(lambda:call(bus,"GetBridgeStatus")["enabled"])
        p=host();send(p,{"v":1,"op":"connect","token":token})
        connected=receive(p)
        assert connected["op"]=="connected"
        assert connected.get("features",[])==(["match-v1"] if match else [])
        payload=update(1,"running")
        if match:payload["data"]["matchPath"]=str(observed)
        send(p,payload)
        assert receive(p)["seq"]==1
        assert call(bus,"GetBridgeStatus")["active"]==1
        assert call(bus,"ListActivities")==[]
        rows=wait_cards(server,lambda cards:len(cards)==1 and cards[0].get("progress")==0.5)
        assert rows[0]["actions"]==[] and rows[0]["sourceLabel"]=="Chrome"
        assert "filePath" not in rows[0]
        if match:
            assert rows[0]["id"]=="fixture:observed-download",rows
            assert str(observed) not in json.dumps(rows)
        # Revoke from the trusted local owner while the real host is waiting.
        assert components.pairing.revoke_adapter_local("browser.chrome",confirmed=True)==1
        revoked=receive(p,6)
        assert revoked.get("code")=="REVOKED",revoked
        assert p.wait(timeout=5)==1
        wait(lambda:not call(bus,"GetBridgeStatus")["enabled"] and call(bus,"GetBridgeStatus")["sessions"]==0)
        wait_cards(server,lambda cards:cards==[])
        p=host();send(p,{"v":1,"op":"connect","token":token})
        assert receive(p)["code"]=="FORBIDDEN"
        assert p.wait(timeout=5)==1
        assert components.remove("browser.chrome",confirmed=True)
        assert not Path(installed["host"]).exists() and not Path(installed["manifest"]).exists()
        print("LB_INSTALLED_SHADOW_OK")
    finally:
        for p in procs:
            if p.poll() is None:p.kill();p.wait(timeout=5)
            p.stdin.close();p.stdout.close()
        bus.close_sync(None)
        server.terminate();server.wait(timeout=5);server.stdout.close()
