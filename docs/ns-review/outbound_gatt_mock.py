"""Only private Gio.TestDBus outbound GATT client flow; NEVER system BlueZ.
Remote GATT `Flags` encode attribute properties in BlueZ 5.85, not the
security level of this connection. Device1.Paired is not authentication.
Future live adapter needs separately enforced authenticated encrypted link
proof and a certified recipient dialect. This module has no live entry.
"""
import re
import time

BLUEZ='org.bluez'; DEVICE=BLUEZ+'.Device1'; SERVICE=BLUEZ+'.GattService1'; CHAR=BLUEZ+'.GattCharacteristic1'
DBUS='org.freedesktop.DBus'; ROOT='/org/freedesktop/DBus'; OM='org.freedesktop.DBus.ObjectManager'
S='00009955-0000-1000-8000-00805f9b34fb'; STATUS='00009954-0000-1000-8000-00805f9b34fb'; P2P='00009953-0000-1000-8000-00805f9b34fb'
class Blocked(RuntimeError):pass
def need(ok,code):
    if not ok:raise Blocked(code)
def select(objects,device):
    need(type(device) is str and re.fullmatch(r'/org/bluez/hci[0-9]+/dev_(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}',device),'SelectedDeviceInvalid')
    dev=objects.get(device,{}).get(DEVICE,{})
    need(dev.get('Paired') is True and dev.get('Connected') is True and dev.get('ServicesResolved') is True and dev.get('Blocked') is False,'SelectedDeviceNotReady')
    # Never identify by alias or advertised name. Exact service owner path.
    services=[p for p,v in objects.items() if p.startswith(device+'/') and v.get(SERVICE,{}).get('Device')==device and v[SERVICE].get('UUID')==S and v[SERVICE].get('Primary') is True]
    need(len(services)==1,'SelectedServiceAmbiguous');s=services[0]
    def find(uuid,flag):
        hits=[p for p,v in objects.items() if p.startswith(s+'/') and v.get(CHAR,{}).get('Service')==s and v[CHAR].get('UUID')==uuid]
        need(len(hits)==1 and flag in objects[hits[0]][CHAR].get('Flags',[]),'SelectedCharacteristicInvalid')
        return hits[0]
    # Flags prove only read / write-with-response capabilities, NEVER auth.
    return find(STATUS,'read'),find(P2P,'write')

class MockOutbound:
    def __init__(self,tb,*,armed=False,device,approved_local_owner,authorized_reference,link_guard,go_guard,deadline):
        from gi.repository import Gio,GLib
        # A TestDBus object is mandatory, and this constructor itself creates
        # a private-bus connection. No system address/connection injection.
        need(armed is True and approved_local_owner is True and authorized_reference is True and isinstance(tb,Gio.TestDBus),'MockOnly')
        need(callable(link_guard) and callable(go_guard) and time.monotonic()<deadline<=time.monotonic()+60,'MockOnly')
        address=tb.get_bus_address();need(type(address) is str and address.startswith('unix:'),'MockOnly')
        self.g,self.v=Gio,GLib;self.device=device;self.link_guard=link_guard;self.go_guard=go_guard;self.deadline=deadline;self.used=False
        self.b=Gio.DBusConnection.new_for_address_sync(address,Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        try:self.owner=self._owner();need(self.owner.startswith(':'),'OwnerInvalid')
        except BaseException:self.close();raise
    def _call(self,owner,path,iface,method,params):
        try:
            left=self.deadline-time.monotonic();need(left>0,'Expired')
            return self.b.call_sync(owner,path,iface,method,params,None,self.g.DBusCallFlags.NO_AUTO_START,max(1,int(min(left,2)*1000)),None).unpack()
        except Blocked:raise
        except Exception:raise Blocked('DbusOperationFailed') from None
    def _owner(self):return self._call(DBUS,ROOT,DBUS,'GetNameOwner',self.v.Variant('(s)',(BLUEZ,)))[0]
    def _snapshot(self):
        need(self.owner==self._owner(),'OwnerChanged')
        objects,=self._call(self.owner,'/',OM,'GetManagedObjects',None)
        return select(objects,self.device)
    def _gate(self,expected=None):
        # External mock link guarantee, not D-Bus metadata. Revalidate exact
        # selected owner/device and temporary GO lease per phase.
        need(self.link_guard(self.owner,self.device) is True and self.go_guard() is True,'IndependentEvidenceMissing')
        paths=self._snapshot();need(expected is None or paths==expected,'AttributesChanged');return paths
    def run(self,encode):
        need(not self.used,'Consumed');self.used=True
        paths=self._gate();status_raw=None;wire=None
        try:
            raw,=self._call(self.owner,paths[0],CHAR,'ReadValue',self.v.Variant('(a{sv})',({'offset':self.v.Variant('q',0)},)))
            need(type(raw) is list and 0<len(raw)<=4096 and all(type(x) is int and 0<=x<=255 for x in raw),'StatusShape')
            status_raw=bytearray(raw);raw=None
            self._gate(paths)
            # Pure reference Rust encoder is injected only for the private
            # fixture. Never print status or wire bytes.
            try:wire=encode(status_raw)
            except Exception:raise Blocked('CodecRejected') from None
            need(type(wire) is bytearray and 0<len(wire)<=4096,'CodecRejected')
            self._gate(paths)
            opts={'offset':self.v.Variant('q',0),'type':self.v.Variant('s','request')}
            reply=self._call(self.owner,paths[1],CHAR,'WriteValue',self.v.Variant('(aya{sv})',(list(wire),opts)))
            need(reply==(),'WriteFailed');return True
        finally:
            if status_raw is not None:status_raw[:]=b'\0'*len(status_raw)
            if type(wire) is bytearray:wire[:]=b'\0'*len(wire)
    def close(self):
        if not self.b.is_closed():self.b.close_sync(None)
