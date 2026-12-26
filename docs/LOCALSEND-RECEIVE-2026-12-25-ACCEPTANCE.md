# LocalSend 接收专项候选验收记录

> 以下是 [#7](https://github.com/lbg2002/liquid-glass-studio/pull/7) 的阶段性记录。后续实现见 [3.4.1 复核](REVIEW-3.4.1.md)。

日期：2026-12-25；基线 main：c5f9e0ba25ab611dd55226d12822cabdddacfab4。
候选分支：fix/localsend-receive-2026-12-25。此记录不是正式发布或实机通过证明。

## 变更与证据

| 工作包 | 候选实现 | 证据边界 |
|---|---|---|
| P0-A | 源码安装构建 Rust 服务，归档检查可执行文件；构建原子替换并记录 SHA；包内带 revision，Snapshot 报运行 revision；smart 缺组件时不写入新配置 | 未访问实际 Ubuntu 桌面；旧安装的 v3.3.3/a1ae305 仅来自原诊断报告；旧安装所有权迁移和回滚待验证 |
| P0-B | 移除 Python 临时 HTTP 服务、公告和 POST register 探测；eco 仅邻居 GET/info 与按需被动 UDP；smart 通过 Rust 单 UDP socket Discover / Device 信号；发送 info 保留协议字段但不作为独立公告；off 阻止扫描/发送 | 自动回归待 CI；真实荣耀手机及只支持 register 回调的客户端待验 |
| P0-C | Snapshot 分离 mode、online、tcp_ready、udp_ready、port、last_error、build_revision；TCP 与 UDP 独立故障重建，1–30 秒退避；设置显示原因及应用重试，搜索失败给手动 IP 提示 | 设置状态在打开、应用时刷新，持续实时订阅尚待补齐；线程故障、无网卡及实际界面验证待完成 |
| P1 | getifaddrs + NETLINK_ROUTE 阻塞等待接口/IPv4 地址/路由事件；按局域网接口入组和出站；限速按来源和全局；网络事件清理服务发现缓存 | 休眠恢复、同 IP 重连、VPN 多网卡、面板旧地址清除及 10 分钟功耗需要专项验证；没有新增常驻进程 |

## 自动回归

- tests/test_localsend_client.py 新增 sender-only 不发送组播回调公告与 GET-only 探测断言。
- tests/test_transfer_live.py 新增 TCP 53317 占用、Snapshot 假在线防护、释放后的自动恢复、eco 禁止主动公告。
- 现有 TLS/文件接收、拒绝、内容校验、灵动岛确认、打开与打开目录测试保留。
- 本次执行环境不能直接 clone GitHub，缺 cargo、GJS，不能连接用户主机或手机；以上测试已写入仓库，尚无本轮通过证据。PR 触发现有 Candidate checks，按 PR 实际 SHA 查看结果。

## 实机检查（在用户桌面会话完成，未执行）

先保存旧安装入口和版本、工作树状态及设置，不覆盖有未提交修改的树，不绕过所有权账本，不自动开启 smart。不关闭防火墙。更新前结束所有活动传输，保留旧目录以供回退。

```bash
readlink -f ~/.local/bin/liquid-drop-hub
readlink -f ~/.local/share/gnome-shell/extensions/liquid-glass-studio@lbg2002.github.io
ss -lntup | grep -E '53317|liquid-transfer|localsend'
gdbus call --session --dest io.github.lbg2002.LiquidTransfer \
  --object-path /io/github/lbg2002/LiquidTransfer \
  --method io.github.lbg2002.LiquidTransfer.Snapshot
```

对照安装工作树 HEAD、libexec/liquid-transfer.rev、Snapshot build_revision，确认 TCP/UDP 归属。候选 CI 通过前不得安装到日常工作会话或发布正式 Release。安装时使用同一构建的候选归档，或在干净且所有权一致的源码工作树中执行 install.sh；旧入口指向其他树时先核对账本和回滚方案。重新登录，在设置显式选择 smart 并应用，记录端口与 Snapshot；不打开中转站，从手机发起传输。

| 场景 | 实测证据 | 状态 |
|---|---|---|
| 安装版本/入口/回滚 | 未采集 | BLOCKED |
| 重新登录、关闭面板 10 秒及 10 分钟 | 未采集 | BLOCKED |
| 荣耀手机 10 轮双向、单/多文件、拒绝及取消、SHA256 校验 | 未采集 | BLOCKED |
| Wi-Fi/VPN/休眠唤醒/端口占用/异常恢复 | 未采集 | BLOCKED |
| 10 分钟 CPU、PSS、唤醒、网络包、进程数对照 | 未采集 | BLOCKED |

结论：候选源码已提交；未宣称编译、安装、真机互传、功耗或正式验收通过。
