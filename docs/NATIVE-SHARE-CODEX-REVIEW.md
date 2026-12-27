# 原生近场互传：Codex 独立审查与一次性验收任务

**审查分支专用，不是发布版。** 基于最新 main，已保留
[任务书 NS-01～NS-06](NATIVE-SHARE-2026-12-26.md)、[匿名真实进展与九验收](NATIVE-SHARE-STATUS.md)。
先完整阅读两份文档、全量差异、公开参考固定提交及下面三个安全边界文档。
不得启用实验功能、安装 root helper、发包、真实扫描、连手机、切换网络、调用
sudo 或改变生产设置，除非后续用户本人明确指定一次真实验收阶段。
默认 dry-run；当前没有可用的正式荣耀收/发。禁止以合成或第三方手机 App 代替验收。

## 1. 首要审查目标（从底层到产品）

1. **协议兼容，不再盲试。** G9 已证真实受认证 GATT 七字段荣耀变体；
   G13 普通 STA 初始认证超时、NM SSID_NOT_FOUND，专用秘密代理确实供给一次且同次MAC、精确AP
   均通过。优先审查正规 Wi-Fi Direct group-client 路线（stock 2.11
   p2p_no_group_iface、P2P_GROUP_ADD known credentials、GO device address vs BSSID），
   不再优化已证失败的普通 STA 或猜密码。逐一找到可能在首次实际组网前失败的条件，
   用公开源码和合成负例复现，不堆积仅生成布尔的无效模型。
2. **真正的端到端安全工程。** 审核 secret agent 单次 owner/UUID/path/flags、
   无 PSK 配置文件、程序控制 IPC/Unix socket/SCM_CREDENTIALS/SCM_RIGHTS、
   systemd root-owned 清单及安装边界、进程与事后清理的独立性、80/150秒预算、
   路由/IPv6/forwarding/bridge/同PHY/ifindex、外网/VPN恢复。
   Review4 仅 GO-only 明确本机 PID-bound active local seat，client 与生产门禁不得放宽。
   两机测量明确可能有瞬态新接口 IPv6，不声称协议包级零 RA。
   心跳/超时/双方手工加密交换须实用；若不足，提出有界改进，不取消安全。
3. **数据面与双向。** 实际检验 Rust 接收与反向发送：一次性真实 TLS/WSS/HTTPS
   私有回环、同证书固定、URL/任务令牌、认证清单、路径/符号链接/大小/取消、
   原子不覆盖落盘、分块吞吐。出站真实 BLE 安全证据/荣耀 receiver dialect/GO
   监听身份仍未确认；不得依据入站空 key 推断反向认证。
4. **工程和 UX。** 在证明真机以后再进入 NS-02～NS-06；中转站保持 LocalSend 与
   Native 两协议独立并列、事件驱动、共享卡片/状态/取消/错误恢复/打开文件与目录，
   同名设备不跨协议合并或自动 fallback。依靠既有 LiquidSend架构，避免常驻
   进程、长轮询、大依赖和桌面阻塞。审查安装升级/低功耗/多屏 GNOME。
5. 逐项以 PASS/FAIL/BLOCKED、固定证据、产生的代码改动与最小复现登记，
   不得自动生成 root 认证证明、伪造实机结果、隐瞒失败、发布正式 Release。
   不把普通用户可替换的工作树代码作为 root 入口。

相关设计：
- [接收安全与门控](ns-review/NS01-RECEIVER-REVIEW.md)
- [安全接口](ns-review/NS01-SECURITY-INTERFACE.md)
- [L2 校准、独立恢复及测量局限](ns-review/P2P-HARDWARE-CALIBRATION.md)
- [反向发送与只读 STATUS](ns-review/NATIVE-SEND-OFFLINE.md)

## 2. 离线编译与回归命令

使用缓存依赖；缺失任何组件记 BLOCKED，不自动获取私有凭据或运行系统服务。
以下命令均从仓库根目录执行，测试 socket/DBus 为私有 mock 或本机回环，
不使用真实手机。先审查测试源码与安全范围再执行。

```bash
export CARGO_TARGET_DIR="$(mktemp -d)"
cargo build --offline --locked --release --manifest-path docs/ns-review/p2p-rust/Cargo.toml --bins
cargo test --offline --locked --manifest-path docs/ns-review/p2p-rust/Cargo.toml
chmod go-w "$CARGO_TARGET_DIR/release/ns01-receiver-status"
export NS01_SHAPE_BIN="$CARGO_TARGET_DIR/release/ns01-shape"
export NS01_OUTBOUND_FIXTURE_BIN="$CARGO_TARGET_DIR/release/ns01-outbound-fixture"
export NS01_RECEIVER_STATUS_BIN="$CARGO_TARGET_DIR/release/ns01-receiver-status"
ulimit -c 0
/usr/bin/python3 -B -m unittest discover -s docs/ns-review -p 'test_*.py' -v
/usr/bin/python3 -B -m unittest discover -s tests -p 'test_native*.py' -v
/usr/bin/python3 -B scripts/native-share-discovery-probe.py
/usr/bin/python3 -B scripts/native-share-g6-local.py
/usr/bin/python3 -B scripts/native-share-p2p-local.py
/usr/bin/python3 -B scripts/native-share-p2p-calibration.py
/usr/bin/python3 -B scripts/native-share-receiver-status.py
```

如需审查 DEB 构建，**只生成**临时审阅包、检查 root:root 文件模式、sha256 清单、
固定 helper、无维护脚本、无自启动/权限策略；禁止安装。生成物、target、私有日志、
凭据、真实设备标识绝不提交。编译器可复现性、超时与非覆盖清理必须验证。
目录 `docs/ns-review` 是隔离实验，尚未加入生产构建路径。
`--run*`、`--advertise` 等实际开关与 dry-run 严格区分，未经用户新的确切批准不得执行。

## 3. 只进行一次有判别力的硬件/手机验证前的准备

先完成审查并修正所有已知可离线复现的问题、完整负例与独立复核，再向用户提出
一次集中本机风险批准，避免多轮无明确阶段诊断的试验：

- 仅用户本人设备，保存原网络和文件工作状态，已有 review3 审阅 helper 不是运行授权。
  同基真实 P2P 需受控双机（client 有线，GO 可仅在真实 PID-bound 本地 seat
  明确另行批准短时完全断网），验证 GO/client 的同基 ifindex/type、无新增数据
  接口或 L3 配置、独立清理及原 profile/MAC/路由/DNS/VPN 恢复。实际故障风险需明示，
  单次 L2 不签生产硬件证书、不传任何用户文件。
- 若正规 P2P 与安全恢复未真实证明，明确 BLOCKED，不要求手机反复点击。
  完成前置后，仅一次合成测试文件，原生手机系统分享入口、本人一次确认、
  精确选定设备、绑定实际 interface/peer、有效首见证书本人核对及后续精确 pin，
  真实接收、大小/SHA 完全一致、原子发布、回滚核验。若失败仅固定阶段枚举，
  不自动尝试其它密码/网络/协议。
- 反向 STATUS 只读诊断单独本人新批准，读一次且无 P2P 写，先证当前 authenticated
  LE 与安全 GO/listener scope，才安排真实反向发送。无法合法认证则 BLOCKED。
- 通过前置安全和首次真实文件后，按任务书 A01～A09、三种网络条件及正式
  十轮矩阵、大文件、多文件、故障与升级、功耗验收，才允许生产集成/发布。

最终提供按优先级的审计报告、可审查的小批提交、准确测试计数、真实未验项和唯一下一步。
不将用户之前同意的小范围测量当作正式发布或新风险授权。
