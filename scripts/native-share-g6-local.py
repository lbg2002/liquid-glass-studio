#!/usr/bin/python3
"""Owner-operated one-command G6 fixture trial. No automatic remote execution."""
import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys

BASE=Path(__file__).resolve().parent
def load_trial():
    spec=importlib.util.spec_from_file_location("trial",BASE/"native-share-personal-trial.py")
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def select_station(net):
    bus=net.PrivateBus()
    try:
        p=bus.prop
        candidates=[str(d) for d in p(net.ROOT,net.NM,"Devices")
            if p(d,net.DEV,"DeviceType")==2 and p(d,net.DEV,"Managed")
            and p(d,net.DEV,"State")==100 and p(d,net.DEV,"ActiveConnection")!="/"]
        if len(candidates)!=1:raise ValueError()
        return candidates[0]
    finally:bus.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run",action="store_true")
    p.add_argument("--run-local-fixture",action="store_true")
    p.add_argument("--review-schema-on-reject",action="store_true")
    p.add_argument("--honor-ble-protected",action="store_true")
    p.add_argument("--allow-ssid-psk-candidate",action="store_true")
    p.add_argument("--allow-private-secret-agent",action="store_true")
    p.add_argument("--decoder")
    p.add_argument("--receiver")
    a=p.parse_args()
    if a.dry_run or not a.run_local_fixture:
        print("干运行：不读取系统设备、不启动蓝牙或网络。");return 0
    if not a.allow_private_secret_agent:
        print("本次需明确允许专用内存密码代理（--allow-private-secret-agent）；未允许，未启动。")
        return 2
    trial=load_trial()
    if not trial.owner_local_terminal():
        print("请在本机本人登录的图形桌面终端运行；不会从远程或非交互终端启动。");return 2
    if not a.decoder or not a.receiver:
        print("必须明确指定已审查的构建二进制绝对路径，未启动。");return 2
    decoder=Path(a.decoder);receiver=Path(a.receiver)
    if not decoder.is_absolute() or not receiver.is_absolute():return 2
    if not decoder.is_file() or not receiver.is_file():
        print("实验二进制不存在，请先离线构建后再试。");return 2
    try:station=select_station(trial.load_network())
    except Exception:
        print("未找到唯一活动且受管理的Wi-Fi设备，已停止，网络不变。");return 2
    print("实验文件：NS01-test-G6.png（275字节）。请已下载到荣耀手机，并先使用系统蓝牙设置完成设备配对和数字核对。")
    print("终端提示 TRIAL_READY 后，在手机文件管理器选择原生分享。若出现 PIN_REQUIRED=指纹，首次证书不能证明手机身份；仅本人确认本次固定该证书时，将内容复制为 PIN=指纹输入。")
    print("如果任何环节失败，程序停止，不会自动放宽安全边界；短时Wi-Fi切换将由独立NM检查点恢复。",flush=True)
    cmd=["/usr/bin/python3","-u",str(BASE/"native-share-personal-trial.py"),
         "--run-local","--allow-private-secret-agent","--confirm-owner-device","--allow-local-wifi-mac-disclosure",
         "--allow-authenticated-p2p-decode","--allow-wifi-interruption",
         "--allow-session-gateway-candidate","--approve-known-test-file",
         "--station-device",station,"--decoder",str(decoder),"--receiver",str(receiver),
         "--fixture-name","NS01-test-G6.png","--fixture-size","275",
         "--fixture-sha256","10536d3a049f02a279d53af3f5732838012dc1bc01d8a9cbedde329da2747d4c"]
    if a.review_schema_on_reject:cmd.append("--review-schema-on-reject")
    if a.honor_ble_protected:cmd.append("--honor-ble-protected")
    if a.allow_ssid_psk_candidate:cmd.append("--allow-ssid-psk-candidate")
    return subprocess.run(cmd).returncode

if __name__=="__main__":
    try:raise SystemExit(main())
    except (KeyboardInterrupt,Exception):
        print("实验停止。请按终端显示的回滚状态记录核验原网络。",flush=True)
        raise SystemExit(2)
