#!/usr/bin/python3
"""One-shot explicit local owner STATUS READ ONLY probe. Dry-run default.
No radio action on import; no scan, pair, trust changes, P2P write, Wi-Fi,
file transfer, or raw STATUS output. Authentication level is UNVERIFIED:
BlueZ client D-Bus metadata does not expose current ATT security level.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

BLUEZ='org.bluez';DEV=BLUEZ+'.Device1'; SVC=BLUEZ+'.GattService1'; CHAR=BLUEZ+'.GattCharacteristic1'
DBUS='org.freedesktop.DBus'; ROOT='/org/freedesktop/DBus'; OM='org.freedesktop.DBus.ObjectManager'
SERVICE='00009955-0000-1000-8000-00805f9b34fb';STATUS='00009954-0000-1000-8000-00805f9b34fb';P2P='00009953-0000-1000-8000-00805f9b34fb'
PATH_RE=r'/org/bluez/hci[0-9]+/dev_(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}'
SHAPES={'INVALID_OR_UNKNOWN','NOT_READY','EMPTY_OR_ABSENT_KEY','UNRECOGNIZED_KEY','KNOWN_REFERENCE_CANDIDATE'}
KEYS={'UNKNOWN','ABSENT_OR_NULL','EMPTY','P256_SPKI','UNRECOGNIZED'}
REPORT_KEYS={'STATUS_SHAPE','SCHEMA_KNOWN','STATE_READY','PUBLIC_KEY_SHAPE','MAC_SHAPE_VALID'}
class Blocked(RuntimeError):pass
def need(ok,code):
    if not ok:raise Blocked(code)

def owner_local_terminal():
    if not(sys.stdin.isatty() and sys.stdout.isatty()) or any(os.environ.get(k) for k in ('SSH_CONNECTION','SSH_CLIENT','SSH_TTY')) or not(os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')):return False
    try:
        r=subprocess.run(['/usr/bin/loginctl','list-sessions','--no-legend','--no-pager'],check=True,capture_output=True,text=True,timeout=3)
        for line in r.stdout.splitlines():
            cols=line.split()
            if len(cols)<2 or cols[1]!=str(os.getuid()):continue
            p=subprocess.run(['/usr/bin/loginctl','show-session',cols[0],'-p','Active','-p','Remote','-p','Seat','-p','Type'],check=True,capture_output=True,text=True,timeout=3)
            x=dict(y.split('=',1) for y in p.stdout.splitlines() if '=' in y)
            if x.get('Active')=='yes' and x.get('Remote')=='no' and x.get('Seat')=='seat0' and x.get('Type') in ('wayland','x11'):return True
    except Exception:pass
    return False

class Bus:
    def __init__(self,conn,expected_uid):
        from gi.repository import Gio,GLib
        self.b,self.g,self.v=conn,Gio,GLib;self.expected_uid=expected_uid
        self.owner=self._owner();need(self.owner.startswith(':'),'OWNER_INVALID')
        uid,=self._call(DBUS,ROOT,DBUS,'GetConnectionUnixUser',GLib.Variant('(s)',(self.owner,)),2)
        need(uid==expected_uid,'OWNER_INVALID')
    def _call(self,owner,path,iface,method,params,timeout):
        try:return self.b.call_sync(owner,path,iface,method,params,None,self.g.DBusCallFlags.NO_AUTO_START,int(timeout*1000),None).unpack()
        except Exception:raise Blocked('DBUS_FAILED') from None
    def _owner(self):return self._call(DBUS,ROOT,DBUS,'GetNameOwner',self.v.Variant('(s)',(BLUEZ,)),2)[0]
    def same_owner(self):
        try:return self.owner==self._owner()
        except Exception:return False
    def snapshot(self):
        need(self.same_owner(),'OWNER_CHANGED')
        return self._call(self.owner,'/',OM,'GetManagedObjects',None,3)[0]
    def connect(self,path):return self._device_method(path,'Connect',12)
    def disconnect(self,path):return self._device_method(path,'Disconnect',5)
    def _device_method(self,path,method,timeout):
        need(self.same_owner() and bool(re.fullmatch(PATH_RE,path)) and method in ('Connect','Disconnect'),'OWNER_CHANGED')
        return self._call(self.owner,path,DEV,method,None,timeout)==()
    def read(self,path):
        need(self.same_owner() and bool(re.fullmatch(PATH_RE+r'/service[0-9a-fA-F]+/char[0-9a-fA-F]+',path)),'OWNER_CHANGED')
        raw,=self._call(self.owner,path,CHAR,'ReadValue',self.v.Variant('(a{sv})',({'offset':self.v.Variant('q',0)},)),5)
        need(type(raw) is list and 0<len(raw)<=4096 and all(type(x) is int and 0<=x<=255 for x in raw),'STATUS_SHAPE')
        return bytearray(raw)
    def close(self):self.b.close_sync(None)

def device(objects,path):
    need(type(path) is str and bool(re.fullmatch(PATH_RE,path)),'SELECTED_INVALID')
    p=objects.get(path,{}).get(DEV,{})
    need(p.get('Paired') is True and p.get('Blocked') is False,'SELECTED_NOT_PAIRED')
    need(type(p.get('Connected')) is bool,'STATUS_UNAVAILABLE')
    return p

def attributes(objects,path):
    # Only exact selected device's single service and characteristic objects.
    d=device(objects,path);need(d['Connected'] is True and d.get('ServicesResolved') is True,'SERVICES_NOT_READY')
    services=[p for p,v in objects.items() if p.startswith(path+'/') and v.get(SVC,{}).get('Device')==path and v[SVC].get('UUID')==SERVICE and v[SVC].get('Primary') is True]
    need(len(services)==1,'SERVICE_MISSING_OR_AMBIGUOUS');s=services[0]
    def paths(uuid,flag):
        return [p for p,v in objects.items() if p.startswith(s+'/') and v.get(CHAR,{}).get('Service')==s and v[CHAR].get('UUID')==uuid and flag in v[CHAR].get('Flags',[])]
    # Reject duplicates even if only one advertises the needed property.
    matches=[p for p,v in objects.items() if p.startswith(s+'/') and v.get(CHAR,{}).get('Service')==s and v[CHAR].get('UUID')==STATUS]
    need(len(matches)==1 and paths(STATUS,'read')==matches,'STATUS_MISSING_OR_AMBIGUOUS')
    p2p=[p for p,v in objects.items() if p.startswith(s+'/') and v.get(CHAR,{}).get('Service')==s and v[CHAR].get('UUID')==P2P]
    return matches[0],len(p2p)==1 and paths(P2P,'write')==p2p

def can_connect(p):
    # BlueZ Device1.Connect/Disconnect affect the selected device's profiles;
    # automatic connect only for already trusted, random-address (LE-only)
    # disconnected devices under separate owner confirmation. No profile,
    # trust or PreferredBearer modification. Public/dual-mode: require the
    # user to connect themselves through existing system UI first.
    return p.get('Connected') is False and p.get('Trusted') is True and p.get('AddressType')=='random'

def probe(bus,path,classify,*,approved=False,allow_connect=False):
    report={'STATUS_READ_ATTEMPTED':False,'STATUS_READ':False,'P2P_WRITE_CAPABLE':False,'STATUS_SHAPE':'UNAVAILABLE','SCHEMA_KNOWN':None,'STATE_READY':None,'PUBLIC_KEY_SHAPE':'UNKNOWN','MAC_SHAPE_VALID':None,'AUTH_LEVEL':'UNVERIFIED','OUTBOUND_WRITE':'BLOCKED','CONNECTION':'NONE','CLEANUP':'NOT_NEEDED','RESULT':'BLOCKED'}
    begun=False;ownership_uncertain=False;raw=None
    try:
        need(approved is True,'CONSENT_REQUIRED');p=device(bus.snapshot(),path)
        if p['Connected']:
            report['CONNECTION']='PREEXISTING'
        else:
            need(allow_connect is True and can_connect(p),'CONNECT_NOT_AUTHORIZED_OR_LE_ONLY_UNVERIFIED')
            # A successful Connect reply on the initially disconnected, exact
            # selected device is our only ownership evidence. A timeout or
            # ambiguous error must NEVER justify blanket Disconnect.
            ownership_uncertain=True
            need(bus.connect(path) is True,'CONNECT_FAILED');begun=True;ownership_uncertain=False
            report['CONNECTION']='STARTED_BY_PROBE';report['CLEANUP']='UNVERIFIED'
        deadline=time.monotonic()+8
        while True:
            p=device(bus.snapshot(),path)
            if p.get('Connected') is True and p.get('ServicesResolved') is True:break
            need(time.monotonic()<deadline,'SERVICES_NOT_READY');time.sleep(.15)
        a,p2p=attributes(bus.snapshot(),path);report['P2P_WRITE_CAPABLE']=p2p
        need(bus.same_owner(),'OWNER_CHANGED')
        report['STATUS_READ_ATTEMPTED']=True
        raw=bus.read(a);report['STATUS_READ']=True
        # Recheck owner/device/characteristic following read; no retries.
        need(bus.same_owner() and attributes(bus.snapshot(),path)==(a,p2p),'ATTRIBUTES_CHANGED')
        result=classify(raw)
        need(type(result) is dict and set(result)==REPORT_KEYS and result['STATUS_SHAPE'] in SHAPES and result['PUBLIC_KEY_SHAPE'] in KEYS and type(result['SCHEMA_KNOWN']) is bool and all(result[k] is None or type(result[k]) is bool for k in ('STATE_READY','MAC_SHAPE_VALID')),'CLASSIFIER_REJECTED')
        report.update(result)
        report['RESULT']='READ_ONLY_OBSERVED'
    except Blocked as e:report['RESULT']=str(e)
    except (Exception,KeyboardInterrupt):report['RESULT']='BLOCKED'
    finally:
        if type(raw) is bytearray:raw[:]=b'\0'*len(raw)
        if ownership_uncertain:report['CLEANUP']='CONNECTION_OWNERSHIP_UNVERIFIED'
        if begun:
            try:
                # Never disconnect a preexisting or replacement device or
                # when BlueZ owner/paired/trusted/LE identity changes. Owner
                # explicitly approved isolated idle use of selected device.
                p=device(bus.snapshot(),path)
                need(bus.same_owner() and p.get('Trusted') is True and p.get('AddressType')=='random','CLEANUP_UNVERIFIED')
                if p['Connected']:need(bus.disconnect(path) is True,'CLEANUP_UNVERIFIED')
                report['CLEANUP']='VERIFIED' if not device(bus.snapshot(),path)['Connected'] else 'UNVERIFIED'
            except Exception:report['CLEANUP']='UNVERIFIED'
    return report

def classifier(path):
    p=Path(path)
    s=p.lstat();need(p.is_absolute() and stat.S_ISREG(s.st_mode) and s.st_uid in (0,os.getuid()) and not s.st_mode&0o022 and s.st_mode&0o111,'CLASSIFIER_UNAVAILABLE')
    def classify(raw):
        r=subprocess.run([str(p),'--explicit-one-status-shape-only'],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=3,check=True,env={})
        need(len(r.stdout)<=512,'CLASSIFIER_REJECTED');return json.loads(r.stdout.decode('ascii'))
    return classify

def select_local(objects):
    # Local user-facing selector only; no address, path, serial, or STATUS
    # data printed. The aliases are needed solely for human selection.
    rows=[]
    for path,v in objects.items():
        p=v.get(DEV,{})
        if re.fullmatch(PATH_RE,path) and p.get('Paired') is True and p.get('Blocked') is False:
            alias=p.get('Alias','')
            if type(alias) is not str:alias=''
            alias=''.join(c for c in alias if c.isprintable() and c not in '\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069')[:80]
            # Aliases which are raw MAC addresses are not printed.
            if re.fullmatch(r'(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}',alias):alias=''
            rows.append((path,alias or '未命名已配对设备'))
    if not rows:return None
    for i,(_,alias) in enumerate(rows,1):print(f'{i}. {alias}')
    try:i=int(input('只选本人已配对荣耀 Magic6 的编号（0取消）: '))
    except (ValueError,EOFError,KeyboardInterrupt):return None
    return rows[i-1][0] if 1<=i<=len(rows) else None

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--run-local-read-only',action='store_true');a.add_argument('--classifier');args=a.parse_args()
    if not args.run_local_read_only:print('DRY_RUN: no scan, connect, read or write.');return 0
    if not owner_local_terminal():print('BLOCKED: local owner terminal required');return 2
    if not args.classifier:print('BLOCKED: anonymous classifier required');return 2
    try:codec=classifier(args.classifier)
    except Exception:print('BLOCKED: classifier unavailable');return 2
    # Apply process-only core hardening before any raw STATUS can enter.
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'docs/ns-review'))
        from p2p_process_hardening import protect_current_process
        need(protect_current_process() is True,'PROCESS_HARDENING_FAILED')
    except Exception:print('BLOCKED: process hardening failed');return 2
    from gi.repository import Gio
    bus=None
    try:
        # No system connection before actual local owner gate above.
        address=Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM,None)
        conn=Gio.DBusConnection.new_for_address_sync(address,Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        bus=Bus(conn,0);objects=bus.snapshot();path=select_local(objects)
        if path is None:return 2
        p=device(objects,path);allow=False
        print('仅本次读取所选本人手机的一次STATUS；只输出非标识格式枚举，不写P2P、不组网、不传文件，不保存原始内容。')
        if not p['Connected']:
            print('设备尚未连接；仅对已信任且可确认LE-only的设备允许一次正常连接。若本轮启动连接，结束仅尝试断开该设备；请确认目前没有其他应用使用它。蓝牙系统不提供独占连接凭证。其他设备不会连接或断开。')
            if not can_connect(p):print('BLOCKED: connect using the normal desktop UI first, then retry read-only.');return 2
            allow=input('授权本次短时连接和回收？输入 确认 : ').strip()=='确认'
            if not allow:return 2
        if input('本人确认上述只读诊断？输入 确认 : ').strip()!='确认':return 2
        report=probe(bus,path,codec,approved=True,allow_connect=allow)
        for k,v in report.items():print(k+'='+('UNKNOWN' if v is None else str(v).lower() if type(v) is bool else str(v)))
        return 0 if report['RESULT']=='READ_ONLY_OBSERVED' and report['CLEANUP'] in ('NOT_NEEDED','VERIFIED') else 2
    except (Exception,KeyboardInterrupt):print('BLOCKED: read-only probe stopped');return 2
    finally:
        if bus is not None:
            try:bus.close()
            except Exception:pass
if __name__=='__main__':raise SystemExit(main())
