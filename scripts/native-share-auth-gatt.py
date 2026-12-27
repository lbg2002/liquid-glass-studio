#!/usr/bin/python3
"""Opt-in paired authenticated GATT reference window. No network/file transfer.
Dry run by default; actual use requires supervised owner choice, numeric pairing
completed through standard system settings, and explicit local MAC disclosure.
Never adds/removes pairings or changes adapter configuration.
"""
import argparse
import base64
import importlib.util
import json
import os
import re
import resource
import select
import signal
import socket
import struct
import sys
import subprocess
import time
from pathlib import Path

def _load(name,filename):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(filename))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class Gate:
    """One selected peer, one authenticated read then one complete write."""
    def __init__(self,owner,peer,deadline,active):
        self.owner=owner
        self.peer=peer
        self.deadline=deadline
        self.active=active
        self.read_seen=False
        self.used=False
    def correct_link(self,sender,options):
        try:
            return (not self.used and time.monotonic()<self.deadline and
                sender==self.owner and str(options.get("device",""))==self.peer and
                str(options.get("link","")).lower()=="le" and self.active())
        except Exception:
            return False
    def read(self,sender,options):
        if not self.correct_link(sender,options):
            return False
        self.read_seen=True
        return True
    def write(self,sender,options):
        if not self.correct_link(sender,options) or not self.read_seen:
            return False
        # A denied write from the selected authenticated device consumes this
        # generation. Never retry or prepare fragments in a second callback.
        self.used=True
        return not options.get("prepare-authorize",False) and int(options.get("offset",0))==0

def select_owner_peer(peers):
    if not peers:
        print("没有已配对设备。请先在系统蓝牙设置完成手机数字核对配对，再运行。")
        return None
    for i,(_,name) in enumerate(peers,1):print(f"{i}. {name}")
    try:choice=int(input("请选择你本人荣耀Magic6的编号（0取消）: "))
    except (ValueError,EOFError):return None
    return peers[choice-1][0] if 1<=choice<=len(peers) else None


def confirm_owner_trial(a):
    """Display the full local per-session authorization once, after selection."""
    print("仅本次：确认所选设备是本人已配对手机；允许短时蓝牙发现（本机Wi-Fi MAC可见，临时连接只使用本次同一真实MAC）、认证加密BLE内存解析临时参数。")
    if a.allow_honor_ble_protected:
        print("荣耀空key变体仅依赖认证加密BLE保护，无额外应用层密钥；不回退、不保存凭据。允许一次指定SSID定向扫描，不记录其他网络；freq未指定时仅核验并锁定唯一匹配AP的真实频率。")
    print("允许本机Wi-Fi短时切换（互联网/VPN可能中断）、"+("150秒" if a.allow_private_p2p_helper else "90秒")+"NM检查点自动回滚并核对原连接、路由、VPN、DNS；仅临时接口私有路由，不改已有配置或默认路由；允许本轮临时网络的DHCP网关候选。")
    if a.allow_private_p2p_helper:
        print("另仅本次允许真正Wi-Fi Direct独立系统helper：标准系统授权后暂时交接原选定Wi-Fi给私有supplicant；只该同一基接口、暂时IPv6属性与精确私表路由、独立80秒运行上限、最多两段20秒停止及清理（清理自身17秒预算），150秒NM检查点回滚；故障情况下最长约150秒后才开始恢复旧网，恢复验证另留最多20秒；秘密只在内存私有IPC，不写配置文件，不修改日用profile；内存副本仍可能存在或swap。未验证实际P2P客户端/同一基接口即停止。")
    if a.allow_private_secret_agent:
        print("另允许本次专用内存密码代理：仅向经确认的NetworkManager服务端、精确本轮连接请求交付一次临时PSK；不写密码文件、不保存、不获取其他连接秘密。系统可在已核验tmpfs的/run目录写root 0600不含密码的临时配置元数据，结束核验删除；进程内存仍可能被系统swap。")
    if a.allow_ssid_psk_candidate:
        print("另允许精确MAC映射缺证时，唯一新鲜精确SSID/频率/WPA2候选使用本轮PSK关联一次；伪同名AP存在拒绝或首次连接风险，不代表已验证手机身份，不允许其他候选、存储或自动信任。")
    if a.allow_local_schema_review:
        print("若结构拒绝，另允许本机显示最多16个顶层短字段名/类型（名称或含身份信息），不显示值、不保存、不上传，由你自行脱敏。")
    print(f"仅接收已知测试文件 {a.trial_fixture_name}（{a.trial_fixture_size} 字节），校验完整性后保存。首次TLS证书指纹必须另行确认；系统Polkit授权也仍需本人操作。",flush=True)
    try:return input("同意上述本次全部范围请输入 确认（其他输入取消）: ").strip()=="确认"
    except EOFError:return False


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true")
    p.add_argument("--confirm-owner-device",action="store_true")
    p.add_argument("--allow-local-wifi-mac-disclosure",action="store_true")
    p.add_argument("--allow-authenticated-p2p-decode",action="store_true")
    p.add_argument("--decoder")
    p.add_argument("--pick-paired-device",action="store_true")
    p.add_argument("--trial-handoff-fd",type=int)
    p.add_argument("--allow-trial-transfer",action="store_true")
    p.add_argument("--allow-local-schema-review",action="store_true")
    p.add_argument("--allow-honor-ble-protected",action="store_true")
    p.add_argument("--owner-trial-confirmation",action="store_true")
    p.add_argument("--allow-ssid-psk-candidate",action="store_true")
    p.add_argument("--allow-private-secret-agent",action="store_true")
    p.add_argument("--allow-private-p2p-helper",action="store_true")
    p.add_argument("--trial-fixture-name")
    p.add_argument("--trial-fixture-size",type=int)
    a=p.parse_args()
    if not a.run:
        print("Dry run: no radio, pairing, credential or network activity.")
        return 0
    if not (a.confirm_owner_device and a.allow_local_wifi_mac_disclosure and a.allow_authenticated_p2p_decode and a.decoder and Path(a.decoder).is_absolute()):
        p.error("explicit supervised owner selection, MAC disclosure, authenticated decode and absolute trusted decoder required")
    if (a.trial_handoff_fd is not None) != a.allow_trial_transfer or (a.trial_handoff_fd is not None and a.trial_handoff_fd<3):
        p.error("private handoff and explicit trial transfer authorization must be paired")
    if a.allow_honor_ble_protected and not (a.allow_trial_transfer and a.pick_paired_device and os.isatty(0) and os.isatty(1)):
        p.error("Honor BLE-protected variant requires explicit local owner terminal")
    if a.allow_local_schema_review and not (a.allow_trial_transfer and a.pick_paired_device and os.isatty(0) and os.isatty(1)):
        p.error("schema review requires explicitly approved local owner terminal")
    local_trial=a.pick_paired_device and a.allow_trial_transfer
    if local_trial!=bool(a.allow_private_secret_agent or a.allow_private_p2p_helper) or (a.allow_private_secret_agent and a.allow_private_p2p_helper):
        p.error("one explicit local private network mode required")
    if a.owner_trial_confirmation!=local_trial:
        p.error("local owner trial requires consolidated confirmation")
    if a.allow_ssid_psk_candidate and not (local_trial and a.allow_honor_ble_protected):
        p.error("candidate requires explicit local Honor trial")
    if local_trial and (not a.trial_fixture_name or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}",a.trial_fixture_name) or
            a.trial_fixture_size is None or not 0<=a.trial_fixture_size<=4*1024*1024):
        p.error("explicit bounded trial fixture required")
    # Local mode selects only already paired devices via a visible name/index.
    # Object paths remain only in process memory. Remote supervised mode takes
    # hidden path, never lists or prints private addresses.
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    observer=_load("observer","native-share-gatt-observer.py")
    d=observer.discovery
    DBusGMainLoop(set_as_default=True)
    bus=dbus.SystemBus()
    owner=bus.get_name_owner("org.bluez")
    if a.pick_paired_device:
        if not os.isatty(0) or not os.isatty(1):
            print("Blocked: local terminal required for owner device selection.");return 2
        manager=dbus.Interface(bus.get_object(owner,"/"),"org.freedesktop.DBus.ObjectManager")
        objects=manager.GetManagedObjects(timeout=3)
        peers=[]
        for path,interfaces in objects.items():
            info=interfaces.get("org.bluez.Device1")
            if info is None or not bool(info.get("Paired",False)) or not re.fullmatch(r"/org/bluez/hci0/dev_(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}",str(path)):
                continue
            alias=str(info.get("Alias") or info.get("Name") or "")
            # BlueZ can use the colon-separated address as an alias. Do not
            # expose it; also remove terminal control/bidi and bound display.
            alias=re.sub(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}","",alias)
            alias="".join(c for c in alias if c.isprintable() and c not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")[:80]
            peers.append((str(path),alias or "未命名设备"))
        peer=select_owner_peer(peers)
        if peer is None:return 2
        if local_trial:
            if not confirm_owner_trial(a):return 2
        elif input("确认刚才编号属于你自己已配对的手机？输入 确认 : ").strip()!="确认":return 2
    else:
        from getpass import getpass
        peer=getpass("Enter owner-selected paired BlueZ Device1 object path (hidden): ").strip()
    if not re.fullmatch(r"/org/bluez/hci0/dev_(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}",peer):
        print("Blocked: invalid device selection.");return 2
    adapter=bus.get_object(owner,"/org/bluez/hci0")
    dev=bus.get_object(owner,peer)
    props=dbus.Interface(dev,d.PROPS)
    device_interface="org.bluez.Device1"
    def active():
        return (bus.get_name_owner("org.bluez")==owner and
            bool(props.Get(device_interface,"Paired",timeout=1)) and
            bool(props.Get(device_interface,"Connected",timeout=1)))
    if not bool(props.Get(device_interface,"Paired",timeout=1)):
        print("Blocked: pair the selected owner phone using system Bluetooth settings first.")
        return 2
    if not bool(dbus.Interface(adapter,d.PROPS).Get("org.bluez.Adapter1","Powered",timeout=1)):
        print("Blocked: Bluetooth disabled; unchanged.")
        return 2
    # This helper reads only the local verified adapter MAC; no phone fields.
    public=json.loads(observer.authorized_wifi_status())
    if a.allow_trial_transfer:
        # Same private inherited datagram path as the decoder's parameters;
        # send only the exact MAC disclosed by this GATT STATUS, before the
        # decoder starts. No address in argv/logs/files.
        raw=bytes.fromhex(public["mac"].replace(":",""))
        with socket.socket(fileno=os.dup(a.trial_handoff_fd)) as private:
            if private.send(b"MAC1"+raw)!=10:return 2
            if a.allow_private_p2p_helper:
                # Root helper must be ready under independent watchdog
                # before advertising to the phone; no extra user prompts.
                private.settimeout(65)
                if private.recv(8)!=b"GO1":return 2
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    decoder=[a.decoder,"--authorized-selected-authenticated-gatt"]
    inherited=()
    if a.trial_handoff_fd is not None:
        decoder += ["--private-trial-handoff-fd",str(a.trial_handoff_fd)]
        inherited=(a.trial_handoff_fd,)
        if a.allow_local_schema_review:decoder.append("--local-schema-on-shape-reject")
        if a.allow_honor_ble_protected:decoder.append("--explicit-honor-ble-protected-g7")
    if a.allow_private_p2p_helper:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"docs/ns-review"))
        from p2p_process_hardening import protect_current_process
        if not protect_current_process():return 2
    child=subprocess.Popen(decoder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={},close_fds=True,pass_fds=inherited,bufsize=0)
    if a.trial_handoff_fd is not None:
        os.close(a.trial_handoff_fd)
    loop=GLib.MainLoop()
    nodes=[]
    app_ready=adv_ready=False
    gatt=dbus.Interface(adapter,observer.GATT)
    adv=dbus.Interface(adapter,d.MANAGER)
    cleanup_ok=True
    match=None
    def read_exact(n):
        buf=b""
        until=time.monotonic()+3
        while len(buf)<n:
            left=until-time.monotonic()
            if left<=0 or not select.select([child.stdout],[],[],left)[0]:
                raise ValueError()
            fragment=os.read(child.stdout.fileno(),n-len(buf))
            if not fragment: raise ValueError()
            buf+=fragment
        return buf
    def stop(*_):
        loop.quit()
        return False
    try:
        n=struct.unpack(">H",read_exact(2))[0]
        if not 1<=n<=128: raise ValueError()
        public["key"]=base64.b64encode(read_exact(n)).decode("ascii")
        status=json.dumps(public,separators=(",",":")).encode("utf-8")
        gate=Gate(owner,peer,time.monotonic()+80,active)
        def changed(interface,changes,invalidated):
            if interface==device_interface and gate.read_seen and not gate.used and (
                "Connected" in changes and not bool(changes["Connected"]) or "Paired" in changes and not bool(changes["Paired"]) or
                "Connected" in invalidated or "Paired" in invalidated
            ):
                gate.used=True
                GLib.idle_add(stop)
        match=bus.add_signal_receiver(changed,signal_name="PropertiesChanged",dbus_interface=d.PROPS,bus_name=owner,path=peer)
        objects=observer.structures(True)
        # BlueZ 5.85 maps these exact flags to READ/WRITE_AUTHEN (encrypted
        # authenticated link). Paired alone is not sufficient; no fallback
        # to encrypt-only, plain read/write, write-without-response or JustWorks.
        objects[observer.CHAR][observer.CHARACTERISTIC]["Flags"]=dbus.Array(["encrypt-authenticated-read"],signature="s")
        objects[observer.P2P][observer.CHARACTERISTIC]["Flags"]=dbus.Array(["encrypt-authenticated-write"],signature="s")
        class Root(dbus.service.Object):
            @dbus.service.method(observer.OBJECTS,in_signature="",out_signature="a{oa{sa{sv}}}")
            def GetManagedObjects(self): return objects
        class Node(dbus.service.Object):
            def __init__(self,path):
                super().__init__(bus,path)
                self.path=path
            @dbus.service.method(d.PROPS,in_signature="s",out_signature="a{sv}")
            def GetAll(self,iface): return objects[self.path].get(iface,{})
        class Status(Node):
            @dbus.service.method(observer.CHARACTERISTIC,in_signature="a{sv}",out_signature="ay",sender_keyword="sender")
            def ReadValue(self,options,sender=None):
                if not gate.read(sender,options): raise observer.Denied("Denied")
                offset=int(options.get("offset",0))
                if not 0<=offset<=len(status): raise observer.Denied("Denied")
                return dbus.ByteArray(status[offset:])
        class P2P(Node):
            @dbus.service.method(observer.CHARACTERISTIC,in_signature="aya{sv}",out_signature="",sender_keyword="sender",byte_arrays=True)
            def WriteValue(self,value,options,sender=None):
                if not gate.write(sender,options): raise observer.Denied("Denied")
                valid=False
                try:
                    if not 1<=len(value)<=4096: raise ValueError()
                    if os.writev(child.stdin.fileno(),(struct.pack(">H",len(value)),value))!=len(value)+2: raise ValueError()
                    child.stdin.close()
                    child.wait(timeout=2)
                    result=child.stdout.read(2049)
                    if len(result)>2048:raise ValueError()
                    lines=result.splitlines()
                    honor_valid=result==b"ValidatedHonorBleParameters\n" and a.allow_honor_ble_protected and child.returncode==0
                    valid=(result==b"ValidatedTemporaryParameters\n" and child.returncode==0) or honor_valid
                    print("authenticated_reference_decode="+("validated" if valid else "rejected"),flush=True)
                    if honor_valid:print("HONOR_BLE_PROTECTED_VARIANT=validated",flush=True)
                    # Allow only fixed Rust enum/boolean categories. Never
                    # echo an unparsed string from a child or phone.
                    if not valid and child.returncode==0:
                        match=re.fullmatch(rb"Rejected:(Unarmed|Expired|Invalid|Shape|Crypto|Range|HonorId|HonorKey|HonorSsid|HonorPsk|HonorMac|HonorFrequency|HonorPort):(TooLargeOrEmpty|InvalidLocalPublicKey|NotUtf8|JsonIncomplete|JsonMalformed|JsonNonObject|JsonObjectSchemaMismatch|JsonObjectReferenceShape):(Missing|Null|OtherType|Unrecognized|Reflected|Spki|Sec1):(true|false):(true|false):(true|false)",lines[0] if lines else b"")
                        if match:
                            fields=tuple(x.decode("ascii") for x in match.groups())
                            print("G9 reason=%s stage=%s key_format=%s ciphertext_shape=%s unknown_fields=%s prefixed=%s"%fields,flush=True)
                            # Fixed Rust enums allow only these literal categories.
                            types=rb"(?:Missing|Null|String|Array|Object|Number|Boolean|Other)"
                            length=rb"(?:Empty|UpTo32|UpTo64|UpTo128|UpTo192|UpTo384|Over384)"
                            enc=rb"(?:NotString|Empty|Standard|StandardNoPad|UrlSafe|UrlSafeNoPad|AndroidDefaultLf|AndroidDefaultCrlf|Hex|PublicPem|Unrecognized)"
                            pub=rb"(?:None|P256Spki|P256Sec1|P256XY|OtherEcCurve|X25519|Ed25519|OtherSpki|Reflected|Unrecognized)"
                            field=types+b","+length+b","+enc
                            pattern=b"VARIANT key="+field+b","+pub+b" ssid="+field+b" psk="+field+b" mac="+field+b" port="+types+b" id="+types+b" cat="+types+rb" unknown=(?:true|false) duplicate=(?:true|false)"
                            review_start=1
                            if len(lines)>1 and re.fullmatch(pattern,lines[1]):
                                print(lines[1].decode("ascii"),flush=True)
                                review_start=2
                            # All semantic categories at once for the exact
                            # Honor branch; strictly literal fixed enum values.
                            honor_pattern=rb"HONOR_RANGE key=(?:WrongType|Empty|Nonempty) id=(?:WrongType|Empty|Control|AboveLegacyLimit|TooLong|Valid) ssid=(?:WrongType|Empty|Control|TooLong|DirectPrefix|QuotedDirectPrefix|OtherName) psk=(?:WrongType|TooShort|TooLong|NonAsciiOrControl|Invalid64Hex|ValidPassphrase|Valid64Hex) mac_format=(?:WrongType|Colon|Compact|Hyphen|Unrecognized) mac_validity=(?:NotParsed|Zero|Placeholder|MulticastOrBroadcast|Unicast) port=(?:WrongTypeOrOutOfRange|Zero|Valid) freq=(?:WrongTypeOrOutOfRange|Zero|PossibleBandSelector|PossibleChannelNumber|Primary2Ghz|Primary5Ghz|Primary6Ghz|OtherWifiMhz|PossibleKhz|OtherNumber)"
                            if a.allow_honor_ble_protected and len(lines)>review_start and re.fullmatch(honor_pattern,lines[review_start]):
                                print(lines[review_start].decode("ascii"),flush=True)
                                review_start+=1
                            if a.allow_local_schema_review and fields[0]=="Shape" and os.isatty(1):
                                review=lines[review_start:]
                                if review==[b"LOCAL_SCHEMA_UNAVAILABLE"]:
                                    print("LOCAL_SCHEMA_UNAVAILABLE",flush=True)
                                elif (2<=len(review)<=18 and re.fullmatch(rb"LOCAL_SCHEMA_BEGIN duplicates=(true|false)",review[0])
                                    and review[-1]==b"LOCAL_SCHEMA_END" and all(re.fullmatch(rb"LOCAL_SCHEMA_FIELD (?:[A-Za-z][A-Za-z0-9_]{0,23}|\[redacted\]) (?:String|Number|Boolean|Object|Array|Null)",line) for line in review[1:-1])):
                                    print("以下仅本机审阅，字段名也可能含个人标识。不要截图或复制未脱敏内容；程序不会保存或发送。",flush=True)
                                    for line in review: print(line.decode("ascii"),flush=True)
                except (ValueError,OSError,subprocess.SubprocessError):
                    print("authenticated_reference_decode=rejected",flush=True)
                finally:
                    if not (valid and a.allow_trial_transfer):
                        GLib.idle_add(stop)
                # With explicit prior trial authorization, decoder already
                # delivered credentials to a private parent channel. ACK only
                # this protected, selected one-time reference envelope.
                # Parent owns later topology checks, initial certificate and
                # file approval; it can still stop without any transfer.
                if valid and a.allow_trial_transfer:
                    return
                raise observer.Denied("Reference decoding only")
        nodes=[Root(bus,observer.ROOT),Node(observer.SVC),Status(observer.CHAR),P2P(observer.P2P),
            d.Advertisement(bus,d.payload(os.urandom(2),b"lab-NS01-G9" if a.allow_honor_ble_protected else (b"lab-NS01-G7" if a.allow_trial_transfer else b"lab-NS01-AUTH")),loop)]
        def on_error(_): stop()
        def on_adv():
            nonlocal adv_ready
            adv_ready=True
            print("TRIAL_READY" if a.allow_trial_transfer else "Authenticated reference window ready; this is not file reception.",flush=True)
        def on_app():
            nonlocal app_ready
            app_ready=True
            adv.RegisterAdvertisement(d.PATH,{},reply_handler=on_adv,error_handler=on_error,timeout=10)
        for sig in (signal.SIGINT,signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,sig,stop)
        GLib.timeout_add_seconds(80,stop)
        gatt.RegisterApplication(observer.ROOT,{},reply_handler=on_app,error_handler=on_error,timeout=10)
        loop.run()
    finally:
        if match is not None: match.remove()
        for ready,method,path in ((adv_ready,adv.UnregisterAdvertisement,d.PATH),(app_ready,gatt.UnregisterApplication,observer.ROOT)):
            if ready:
                try: method(path,timeout=5)
                except dbus.DBusException as e:
                    if e.get_dbus_name()!="org.bluez.Error.DoesNotExist": cleanup_ok=False
        for node in reversed(nodes): node.remove_from_connection()
        if child.stdin and not child.stdin.closed: child.stdin.close()
        try: child.wait(timeout=2)
        except subprocess.TimeoutExpired: child.kill(); child.wait()
        child.stdout.close()
        print("explicit_cleanup="+str(cleanup_ok).lower(),flush=True)
    return 0 if app_ready and adv_ready and cleanup_ok else 2

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception:
        print("Blocked: authenticated reference window unavailable.",flush=True)
        raise SystemExit(2)
