#!/usr/bin/python3
"""Real two-owner L2 measurement only, inert unless separately approved.
No Honor phone, no transfer, no production certificate, no automatic install.
"""
import argparse
import importlib.util
from pathlib import Path
import os
import select
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"docs/ns-review"))

def load(name):
    spec=importlib.util.spec_from_file_location("calibration_"+name.replace("-","_"),ROOT/"scripts"/(name+".py"))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def wired_token(net,bus):
    try:
        p=bus.prop
        rows=[d for d in p(net.ROOT,net.NM,"Devices") if p(d,net.DEV,"DeviceType")==1 and
            p(d,net.DEV,"State")==100 and p(d,net.DEV,"ActiveConnection")!="/"]
        if len(rows)!=1:return None
        name=p(rows[0],net.DEV,"Interface");path=Path("/sys/class/net")/name
        if not ((path/"device").exists() and not (path/"phy80211").exists() and (path/"carrier").read_text().strip()=="1"):return None
        import socket
        return (name,socket.if_nametoindex(name),p(p(rows[0],net.DEV,"ActiveConnection"),net.AC,"Uuid"))
    except Exception:return None

def compare(token,prompt):
    from p2p_l2_envelope import fingerprint
    print("本机计算指纹："+fingerprint(token),flush=True)
    other=input(prompt).strip().lower()
    return other==fingerprint(token)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--preflight",action="store_true")
    p.add_argument("--run-measurement",action="store_true")
    p.add_argument("--role",choices=("GO","client"))
    p.add_argument("--verify-status")
    p.add_argument("--allow-unwired-go",action="store_true")
    a=p.parse_args()
    if a.allow_unwired_go and (a.role!="GO" or a.verify_status):p.error("--allow-unwired-go is only for GO measurement/preflight")
    print("MEASUREMENT_ONLY=true\nPRODUCTION_CERTIFIED=false",flush=True)
    if not a.preflight and not a.run_measurement and not a.verify_status:
        print("DRY_RUN=true");return 0
    from p2p_l2_parent import installed_measurement
    from p2p_l2_measurement import wired_carrier
    trial=load("native-share-personal-trial");net=trial.load_network()
    b=net.PrivateBus()
    try:
        if a.verify_status:
            if a.run_measurement or a.preflight or a.role:return 2
            path=Path(a.verify_status).absolute()
            state=Path(os.environ.get("XDG_STATE_HOME",str(Path.home()/".local/state"))).absolute()
            if path.name!="rollback-status.json" or path.parent.parent!=state or not path.parent.name.startswith("ns01-local-rollback-") or path.parent.is_symlink():return 2
            record=net.LocalRecoveryJournal(path.parent).read()
            ok=not b.prop(net.ROOT,net.NM,"Checkpoints") and net._local_snapshot(b)==record["baseline_sha256"]
            status=record.get("state")
            print("SAVED_ROLLBACK_STATE="+(status if status in ("pending","restored","unverified","not_modified") else "unknown"))
            print("CURRENT_NETWORK_BASELINE="+("matches" if ok else "unverified"))
            print("只读网络核验不替代独立helper清理证据，不会改动原回滚状态。")
            return 0 if ok and status=="restored" else 2
        wired_initial=wired_token(net,b)
        wired=wired_initial is not None and wired_carrier()
        installed=installed_measurement()
        from p2p_local_seat import local_terminal
        owner_local=local_terminal if a.allow_unwired_go else trial.owner_local_terminal
        local=owner_local()
        control=lambda:owner_local() if a.allow_unwired_go else wired_token(net,b)==wired_initial and wired_carrier()
        print("WIRED_ACTIVE="+str(wired).lower()+"\nREVIEW_HELPER_INSTALLED="+str(installed).lower()+"\nLOCAL_TERMINAL="+str(local).lower())
        if a.allow_unwired_go:print("UNWIRED_GO_LOCAL_SEAT="+str(local).lower())
        ready=(wired or a.allow_unwired_go) and installed and local
        if not a.run_measurement:return 0 if ready else 2
        if a.role is None or not ready:return 2
        from p2p_process_hardening import protect_current_process
        if not protect_current_process():return 2
        from p2p_l2_envelope import invitation,parse_invitation,seal,unseal,fingerprint
        from p2p_l2_parent import MeasurementHelper
        from single_phy_handoff import NMHandoff,handoff
        from p2p_helper_ipc import must
        station=load("native-share-g6-local").select_station(net)
        name,index,local_mac=net._local_station_mac(b,station)
        print("只测你本人两台物理相邻的电脑，"+("本机GO无有线，本人物理登录的本地终端全程在场；client必须保留有线。" if a.allow_unwired_go else "双方有线连接仍活动且本人在场（不能保证代理/VPN控制链不断）。")+"暂时交接原Wi-Fi，最长150秒检查点自动回滚；只修改本轮原基接口IPv6和IPv4 forwarding，结束核验原值；本程序不提供DHCP、RA、转发或文件数据；全局已有转发不改，不能保证外来包级零RA/DHCP。首次测量无法保证异常新接口在监测发现前不出现IPv6 link-local/DAD/MLD，检测即终止。公钥/本机MAC邀请仅在两台本人电脑本地复制；一次性PSK只经加密响应与私有IPC。系统授权仍须本人操作。故障可能无法自动恢复原Wi-Fi/VPN，需要本人本地重新连接或检查恢复；两台先保存工作、保持终端在场，不依赖远程控制。不会签生产证书、不会接入荣耀手机。",flush=True)
        if a.allow_unwired_go:
            print("本机GO将短暂退出原Wi-Fi，互联网、VPN和远程控制连接可能完全断开。恢复由本机独立systemd/NM执行，不依赖互联网；极端失败须本人本地恢复。保持当前物理seat会话活跃，不切换用户/休眠/锁屏。")
            if input("明示接受本机完全断网风险请输入 确认断开GO无线: ").strip()!="确认断开GO无线":return 2
        elif input("同意上述本次风险、两机本人在场且相邻，输入 确认: ").strip()!="确认":return 2
        if a.role=="client":
            key,token=invitation(local_mac)
            print("将公开邀请复制到GO电脑：\n"+token+"\n邀请指纹："+fingerprint(token),flush=True)
            response=input("输入GO电脑显示的加密响应: ").strip()
            if not compare(response,"请从GO电脑屏幕输入响应指纹（不同取消）: "):return 2
            peer=unseal(key,token,response);key=token=response=None
        else:
            token=input("输入本人client电脑显示的公开邀请: ").strip()
            if not compare(token,"请从client电脑屏幕输入邀请指纹（不同取消）: "):return 2
            _,_,peer=parse_invitation(token)
        if not control():return 2
        journal=trial.local_journal(net)
        nm=NMHandoff(net,b,station)
        helper=MeasurementHelper(armed=True,role=a.role,owner_local=owner_local,device=station,peer=peer,allow_unwired_go=a.allow_unwired_go)
        print("L2_HELPER_UNIT="+helper.unit,flush=True)
        peer=None;measured=False
        try:
            with handoff(nm,helper,armed=True,owner_local=owner_local,local_mac=local_mac,journal=journal) as lease:
                if a.role=="GO":
                    response=seal(token,lease.fixture);lease.fixture=None;token=None
                    print("此时GO窗口按原独立80秒截止，不会延长，请立即在client电脑完成响应复制及系统权限。",flush=True)
                    print("将加密响应复制到client电脑：\n"+response+"\n响应指纹："+fingerprint(response),flush=True)
                    response=None
                    while time.monotonic()<lease.deadline-8:
                        must(control(),"CalibrationObserverUnverified")
                        if lease.associated():
                            print("GO_AUTHORIZED_CLIENT=verified",flush=True);measured=True
                            # Keep group until client verification and send no payload.
                            # GO sees authorization before client readback.
                            # Leave time for the client's full four-second hold.
                            hold=time.monotonic()+10
                            must(hold<=lease.deadline-8,"CalibrationTimeout")
                            while time.monotonic()<hold:
                                if not (control() and lease.guard()):measured=False;break
                                time.sleep(.2)
                            break
                        if select.select([sys.stdin],[],[],.1)[0]:
                            sys.stdin.readline();break
                else:
                    measured=lease.guard()
                    print("L2_SAME_BASE_CLIENT="+("verified" if measured else "unverified"),flush=True)
                    end=time.monotonic()+4
                    must(end<=lease.deadline-8,"CalibrationTimeout")
                    while measured and time.monotonic()<end:
                        measured=lease.guard() and control();time.sleep(.2)
        finally:
            if helper.observation_ok is not None:print("INDEPENDENT_OBSERVATION="+("verified" if helper.observation_ok else "unverified"))
        ok=measured and helper.observation_ok is True and journal.read()["state"]=="restored"
        print("CONTROLLED_L2_MEASUREMENT="+("verified" if ok else "unverified"))
        return 0 if ok else 2
    finally:b.close()
if __name__=="__main__":
    try:raise SystemExit(main())
    except (Exception,KeyboardInterrupt):
        print("L2测量已停止或未启动；若已开始，请核验已显示的回滚状态。",flush=True);raise SystemExit(2)
