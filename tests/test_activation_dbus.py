"""Real session bus, independent owners, and private DirectActivate delivery."""
import json, os, subprocess, time
from pathlib import Path
from gi.repository import Gio, GLib
ROOT=Path(__file__).resolve().parents[1]
BUS='io.github.lbg2002.LiquidShell'
PATH='/io/github/lbg2002/LiquidShell/Island'
IFACE=BUS+'.Island'
def connect():
    return Gio.DBusConnection.new_for_address_sync(os.environ['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
def call(c,method,signature,args,result):
    return c.call_sync(BUS,PATH,IFACE,method,GLib.Variant(signature,args),
        GLib.VariantType.new(result),Gio.DBusCallFlags.NONE,2000,None).unpack()[0]
server=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'activation_dbus_fixture.js')])
owner=connect();other=connect()
try:
    for _ in range(50):
        try:
            api=json.loads(call(owner,'GetApiInfo','()',(),'(s)'));break
        except GLib.Error:time.sleep(.05)
    else:raise AssertionError('provider unavailable')
    assert 'island-activation-v1' in api['capabilities']
    seen=[];foreign=[]
    for connection,events in [(owner,seen),(other,foreign)]:
        connection.signal_subscribe(BUS,IFACE,'DirectActivate',PATH,None,
            Gio.DBusSignalFlags.NONE,lambda *a, e=events:e.append(a[5].unpack()))
    payload={'desktopEntry':'org.example.Editor','title':'Editor','actions':[{'id':'restore','label':'Restore'}],
             'activation':{'version':1,'actionId':'restore','windowPath':'/org/example/Editor/window/1'}}
    assert call(owner,'UpsertActivity','(ss)',('qa:activation',json.dumps(payload)),'(b)')
    assert not call(other,'UpsertActivity','(ss)',('qa:activation',json.dumps({'title':'spoof'})),'(b)')
    assert not call(other,'ClearActivity','(s)',('qa:activation',),'(b)')
    loop=GLib.MainLoop();GLib.timeout_add(650,lambda:(loop.quit(),False)[1]);loop.run()
    assert seen==[('qa:activation','restore')],seen
    assert foreign==[],foreign
    assert call(owner,'ClearActivity','(s)',('qa:activation',),'(b)')
    print('ACTIVATION_DBUS_OWNERSHIP_OK')
finally:
    owner.close_sync(None);other.close_sync(None)
    server.terminate();server.wait(timeout=5)
