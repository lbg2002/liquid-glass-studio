#!/usr/bin/python3
"""Separate owner-authorized true P2P experiment; never installs itself.
Default dry-run. Run only after reviewed helper installation and explicit
new owner authorization, not as a fallback from ordinary STA.
"""
import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys
BASE=Path(__file__).resolve().parent

def load(name):
    spec=importlib.util.spec_from_file_location("p2p_local_wrapper",BASE/name)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-local-p2p",action="store_true")
    p.add_argument("--decoder")
    p.add_argument("--receiver")
    a=p.parse_args()
    if not a.run_local_p2p:
        print("P2P owner experiment dry-run; no network or privileged actions")
        return 0
    wrapper=load("native-share-g6-local.py")
    trial=wrapper.load_trial()
    if not trial.owner_local_terminal():
        print("本机图形桌面终端及本人操作是必须条件，未启动。");return 2
    sys.path.insert(0,str(BASE.parent/"docs/ns-review"))
    import p2p_parent_helper
    if not p2p_parent_helper.installed():
        print("经审核的独立root-owned P2P helper或独立硬件/恢复认证缺失，未启动。");return 2
    if not a.decoder or not a.receiver:
        print("必须明确指定已审查的构建二进制绝对路径，未启动。");return 2
    decoder=Path(a.decoder);receiver=Path(a.receiver)
    if not decoder.is_absolute() or not receiver.is_absolute():return 2
    if not decoder.is_file() or not receiver.is_file():return 2
    station=wrapper.select_station(trial.load_network())
    print("正规P2P实验非普通STA重试。选择本人手机并确认完整单次授权后，系统会请求独立helper授权；首次TLS证书仍独立确认。出现未知Wi-Fi密码提示请取消。",flush=True)
    return subprocess.run(["/usr/bin/python3","-u",str(BASE/"native-share-personal-trial.py"),
         "--run-local","--allow-private-p2p-helper","--honor-ble-protected",
         "--confirm-owner-device","--allow-local-wifi-mac-disclosure","--allow-authenticated-p2p-decode",
         "--allow-wifi-interruption","--allow-session-gateway-candidate","--approve-known-test-file",
         "--station-device",station,"--decoder",str(decoder),"--receiver",str(receiver),
         "--fixture-name","NS01-test-G6.png","--fixture-size","275",
         "--fixture-sha256","10536d3a049f02a279d53af3f5732838012dc1bc01d8a9cbedde329da2747d4c"]).returncode

if __name__=="__main__":
    try:raise SystemExit(main())
    except (Exception,KeyboardInterrupt):
        print("P2P实验停止；若已启动网络事务，请核验本机回滚状态。");raise SystemExit(2)
