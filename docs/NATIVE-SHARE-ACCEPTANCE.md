# NS-01 独立审查与集中验证计划 · 2026-12-27

**BLOCKED。荣耀原生接收 0 份，反向发送 0 份，A01～A09 通过 0 项。**
审查起点 479806f，直接父提交为 b11d798。仅审查分支，保留产品默认关闭。
本次没有扫描、发射、切换网络、安装、调用 sudo、签发硬件证明或发布。
本机只读核对到 helper 0.1.0~review3，未核实另一台的当前版本。
[原任务书](NATIVE-SHARE-2026-12-26.md) · [逐项实机记录](NATIVE-SHARE-STATUS.md)

## 失败定位与改动

| 优先级 | 结论 | 证据及最小复现 |
|---|---|---|
| P0 | G13 普通 STA FAIL，根因未完全查明 | 既有现场记录为同次 MAC、精确 AP、一次秘密回复和 GATT 存活，内核初始认证无响应，NM SSID_NOT_FOUND。未到四次握手或 DHCP。没有证据把错误归因于密码、TLS 或断言荣耀仅接受 P2P。禁止 STA 重试。 |
| P0 | 新 client 的安装缺陷 FAIL → 离线 PASS | 本机旧包隔离导入 p2p_ie_identity 报 ModuleNotFoundError。原清单重建后在 targeted_bss 解析合法 IE 时同样失败。1be1a03 将校验留在纯解析器内，避免引入整套 NM 模块。test_privileged_install_guard 在隔离解释器下按清单重建并走真实解析路径。 |
| P0 | 冷缓存与站表 FAIL → 合成 PASS | stock 2.11 的 wpa_supplicant/ctrl_iface.c:5902、13578 和 ctrl_iface_unix.c:207，src/ap/ctrl_iface_ap.c:244、560 表明未命中、空表、最后一站之后可返回零长度数据报。旧控制层先拒绝，客户端无法进入一次定向扫描，GO 也可能在等待首站时退出。StockReplies 两例修复前报 ControlReplyInvalid。只允许精确查询的有凭据空包，超时、错误来源、截断、额外 FD、STA-NEXT FAIL 均不能证明成功。仍需实测内核凭据。 |
| P0 | 正规 Wi-Fi Direct BLOCKED | stock ctrl_iface.c:7163–7179、7222 和 p2p_supplicant.c:5174、6996、7100–7117 支持已知凭据路径。客户端 freq 不等于驱动强制锁频。保存记录使用 GO device，go_bssid 指向数据接口，独立验证 IE、事件设备与频率、STATUS、iw 类型、原 ifindex 和同 PHY。a277125 增加设备替换、频率冲突、缺字段负例。固件、临时接口和实际关联未证。 |
| P0 | 恢复及进程边界部分 PASS | a277125 在首帧前打开接收端凭据。旧路径忽略结束帧，可能把清理成功当作测量成功。现需已认证 D、父进程 X、正常退出、独立观察与 stop-post，异常仍允许有证据的回滚。16b35d4 显式非阻塞排空剩余通知。测试覆盖异常结束、迟到链路、短暂基线匹配、崩溃和电缆丢失。 |
| P1 | 双向数据面离线 PASS，手机 BLOCKED | 7af3eb4 维持单次证书固定、任务令牌、精确本地清单、同名不覆盖、取消与路径限制，补充读后取消、HTTP 行尾和无符号十进制长度检查。每份归档复用 64 KiB 清零缓冲。1 MiB + 37 B 跨记录传输及 SHA/落盘通过。无吞吐指标。试验仍限单文件 4 MiB、归档 8 MiB，发送端有界内存快照，不满足 1 GiB 验收。 |

### 仍然约束验证的边界

- NM 1.54.3 的 src/core/nm-checkpoint.c 包含显式 unmanaged 恢复分支。单设备检查点无法证明 VPN、DNS 或默认路由恢复。保留 80 秒服务、20 秒停止及 20 秒 post-stop、150 秒检查点。匹配原 UUID、MAC、接口、活动 VPN、路由规则与 DNS 摘要且检查点消失，连续至少 1 秒才记 restored。快照匹配不能证明外网可用或无瞬时 IPv6。新接口存在 RA/DAD 暴露窗口，生产隔离仍不成立。
- 保留原专用 SecretAgent 的唯一 owner、路径、UUID、flags 和一次供给限制。P2P 不写 PSK 配置、不走旧 STA。生产硬件证明、client 有线、GO 无线例外的 PID/UID 与本地 seat 守卫不变。拒绝使用可写工作树作为 root 入口。
- 核对 CatShare 034a52b 的 P2pSenderService、cattysend c0b2c75 的 transfer/protocol、mtapy b771d75 的 transport 和 BlueZ 5.85 src/gatt-client.c:845。公开消息格式与手机身份是两项证据。mtapy 禁用证书核验且未实现反向发送，不能照搬。远端特征属性无法证明当前 LE 安全级别。入站空 key 不授权出站写入，首见证书须由独立可信来源核对。反向 STATUS、GO 受限监听和文件认证仍待证明。
- 未进入 NS-02～06。LocalSend、GNOME Shell、中转站、升级与功耗未改未验。后续按协议隔离身份与发现，仅共享确认、取消和进度界面，不按名称合并或自动切换。

## 离线复核

按[交接文档](NATIVE-SHARE-CODEX-REVIEW.md)的环境和默认命令执行，Rust 增加 --no-fail-fast。计数为测试项，含继承用例，不能跨运行相加。

| 范围 | PASS | BLOCKED |
|---|---:|---:|
| Rust 默认 102 项 | 85 | 17 项套接字权限 EPERM |
| Rust 有界内存通道复核 | 98 | 明确排除下列 4 项 OS 传输测试 |
| docs/ns-review Python 186 项 | 166 | 16 项套接字权限，另 4 项私有 D-Bus 无法 bind，分模块限时终止 |
| tests/test_native*.py | 24 | 0 |
| 五个默认 dry-run | 5 | 0 |

内存通道仅替换集成测试的字节传输，原默认 UnixStream 保留。真实 OpenSSL、WSS、HTTPS、ZIP 与落盘均参与。它不能替代系统 IPC。复跑命令如下。

```sh
cargo test --manifest-path docs/ns-review/p2p-rust/Cargo.toml --offline --locked --features memory-loopback --no-fail-fast -- \
  --skip actual_private_trial_entrypoint_scm_rights_loopback_fixture \
  --skip explicit_private_handoff_only_to_inherited_datagram \
  --skip shape_reject_variant_and_local_schema_review_are_separately_scoped \
  --skip honor_exact_g7_requires_separate_flag_no_nonempty_key_fallback_and_private_freq
```

同机同工具链两个独立 target 目录中 5 个 release 二进制逐一 cmp 一致。固定 SOURCE_DATE_EPOCH=1798329600 两次构建 review5 DEB 字节一致，SHA-256 为
`8b075ac2289ade328985cc228c4da8365c7d1db434365514cfe44875bb5f71aa`。
解包复核 root:root、目录和入口 0755、普通文件 0644、28/28 清单摘要、隔离导入通过，控制区仅 control。无安装脚本、自启动或策略。没有安装。现有 CI push 分支列表不含本分支，不计 CI 通过。

## 唯一下一步及一次集中窗口

**先在允许本地 Unix 套接字、回环 TCP 和私有 D-Bus 的离线环境重跑默认全套，禁止跳过。** 要求 Rust 102/102、Python 186/186 与 26/26（接收复核新增两项）、五个 dry-run、构建和清单复核全部通过。当前不启动硬件测试，不要求手机操作。

通过后才单独批准两机 review5 安装和一次仅 L2 校准。旧文档的 review3/4 混用步骤作废。lbg 为有线 client，R7000 为 GO，只有 GO 可另行接受完全断网风险并证明当前本地 PID 所属活动 seat。两机保存工作，不依赖远程控制。先确认可在断网时本地搬运加密响应并当面对照指纹，禁止在聊天或日志粘贴会话材料。不能及时完成则停止，不延时、不重试。

1. 对比两机安装清单与审查源码。先 client 邀请再 GO，唯一目标为同基接口的 2412 MHz 已知组，停用跨接，无 DHCP、文件或手机参与。GO 需为客户端留足 10 秒，client 完整观察 4 秒，均保留退出预算。
2. GO 无启动事件或类型不符，定位私有控制或驱动。定向扫描后无精确 BSS 或 IE 冲突，定位广播与身份。已匹配但无 client 事件，定位组关联。事件通过但新增接口、L3 漂移或站表不符，判拓扑隔离失败。任何一步失败停止并保全匿名阶段，不尝试 STA。
3. 两端分别复核观察器、结束确认、独立清理、原网络基线和实际 VPN/外网。未确认时保持有线和本地控制，按校准文档的只读恢复步骤核实。一次成功不签证、不替代故障矩阵。
4. 仅在安全恢复与端点认证另有证据后才安排荣耀原生一份合成文件、一次确认、双方 SHA 核对。反向只读 STATUS 需独立批准，未确认认证 LE、接收格式和监听归属前禁止写入。三种网络各十轮、故障矩阵及九项验收仍为后续发布前置。
