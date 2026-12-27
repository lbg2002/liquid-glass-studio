# 原生近场互传开发状态（匿名审查快照）

**只供 NS-01 独立 Codex 审查，不是稳定功能。** 基于最新 main
`b11d798d8148f00f0e80d10a26507b10f9380d20`；先前实验基线
`d73694d49bf2dba0e1de75c469adf635aa9d7a1d`。保持生产中转站和
LocalSend 现有实现不动，禁止自动启用、正式发布或声称荣耀原生互传已完成。
完整任务书 [NATIVE-SHARE-2026-12-26.md](NATIVE-SHARE-2026-12-26.md) 不变。
只保留去标识化阶段事实，原始日志、手机资料、真实地址/广播别名、密钥、私有路径、回滚记录均不提交。

## 真机已有证据与未验项

环境：Ubuntu 26.04.1、GNOME 50.1/Wayland、Linux 7.0、BlueZ 5.85、
NetworkManager 1.54.3、stock wpa_supplicant 2.11、iwlwifi 单物理 PHY。
驱动声明支持 P2P-client/GO/device，不等于实测支持任意拓扑。
目标手机 Magic6；系统版本未确认。已由用户操作其系统原生分享，
不是安装额外手机软件、CatShare 或 LocalSend 的替代测试。

| 实验阶段 | 已观察的匿名事实 | 尚不能据此推断 |
|---|---|---|
| 原生发现/早期 GATT | 用户在真实原生分享列表看见试验设备；STATUS read、P2P write 回调陆续实证 | 完整 A01 双入口/十轮、不靠面板发现，以及认证或文件接收 |
| G4–G6 | 严格拒绝格式；保护的 GATT 达完整 JSON 回调，JsonObjectSchemaMismatch，参考格式不兼容；no network mutation | 不是解密、公钥/身份损坏或手机不兼容证明 |
| G7 | 用户另行授权本机顶层结构审阅，仅去标识化结构：id/mac/ssid/psk/key String、port/freq Number，key Empty、catShare Missing；严格未知字段拒绝 | 不证明私有身份或后续 TLS 可信 |
| G8 | 精确格式匹配后 Range 拒绝；随后定位并兼容合法空 id，仅作会话参数，不作为信任 | 未网络连接 |
| G9 | AUTHENTICATED_PARAMETERS=validated、HONOR_BLE_PROTECTED_VARIANT=validated；七字段空 key 仅依赖已认证、加密选定 BLE 链路的会话保护，不回退 ECDH | 不能据此认证任意设备或把临时参数视为已信任 TLS |
| G10 | 有限定向扫描完成，NETWORK_AP_BINDING=ExactBssid、NETWORK_AP_MATCH=verified、checkpoint created；回滚核验 | 未实际 WLAN 关联/文件 |
| G11 | 确切失败 ProfileNotVolatile；NM 1.54.3 volatile 实现正常可使用 /run root-only tmpfs keyfile，并非必然 Filename=""；不是密码错误证据 | 用户选择专用内存秘密代理，禁止密码进入 keyfile（即使 tmpfs） |
| G12 | 专用代理注册、volatile 元数据核验、初始 802.11 auth 超时、未到四次握手/DHCP；回滚和清理通过 | 不是已证错误密码 |
| G13 | 同次声明本机 MAC 与临时 profile 绑定；SECRET_AGENT_OUTCOME=ReplySent、确实一次供给；GATT child 仍活；内核初始认证无响应，NM SSID_NOT_FOUND；原网恢复核验 | 不再重复普通 STA 试错，未证明荣耀一定强制真正 P2P |
| Review2/3/4 | 独立真 P2P helper、单基接口源证据、仅 L2 双机测量程序和安全守卫离线实现；曾在用户两机安装 review3 审阅 helper，GO 机器缺有线，测量未启动。Review4 仅显式无有线 GO 本机 seat 例外已实现离线回归，尚未安装/实测 | 未证明设备硬件行为、完整恢复、组网、数据面或生产可用性 |

G13 已证失败层是普通 802.11 初始认证超时，尚未达到 4-way/DHCP；
不再要求用户重复 STA 或猜口令。准确 AP 同名不是设备可信证据。
真正 Wi-Fi Direct 的公开 AOSP known-group client 和 stock 2.11 源路径
有据可查，但 driver/firmware 同基行为与异常恢复需独立实机测量。

## 公开参考、实现和信任边界

- [cattysend 固定版本](https://github.com/Tinnci/cattysend/tree/c0b2c757279c051c8f1ecc408462ac5a2d53dd8b)；
  [CatShare 固定版本](https://github.com/kmod-midori/CatShare/tree/034a52b67fd1a5834c9cb3de2656dc244f3c3b3b)；
  [mtapy 固定版本](https://github.com/est/mtapy/tree/b771d752914c3e8af718f9f5f1374478a760eaae)（仅审计，不复制 GPL 实现）。
  上游未提供目标真实荣耀验收，拒绝照搬跳过证书、无认证 CTR/默认接受等做法。
- BlueZ 已认证选定 BLE、明确一次性本人操作、有界零化解析、严格 JSON/Base64/公钥/7字段荣耀变体。
  不使用未知格式、错误 key 或无认证失败后的明文回退。不保存原始字段值或密码。
- 临时无线组网：精确同次 BSSID/SSID/freq、受限 AP 扫描、NM volatile 及专用 SecretAgent；
  旧 STA 只留历史实验，不推荐重试。真正 P2P 独立固定 root helper、临时控制 socket、身份精确
  GO client、专用路由与 watchdog；默认生产门禁须独立实际硬件证书。
  [校准/恢复边界](ns-review/P2P-HARDWARE-CALIBRATION.md)；
  Review4 只允许此次 GO-only 本机 PID-bound logind active seat 例外，client/生产限制不变。
  L2 测量不启动 DHCP/RA/跨接或文件数据；监测地址/路由/额外数据接口，不保证线上的包为零，
  也不保证突发新接口在监测前没有 IPv6 link-local/DAD/MLD。
- Rust 独立接收：受限 TLS 首次拒绝观察后本人固定；精确会话、有限 WSS/HTTPS、已认证
  manifest、ZIP/路径/尺寸/哈希、原子不覆盖落盘；错误/取消仅清理本次。
  实际传输仍未建立；暂不提供自动信任或自动接受。
- 反向发送：本地真实私有回环 TLS/WSS/HTTPS 双向合成通过；公开加密 GATT codec 与
  私有模拟 DBus 通过，真实荣耀 receiver STATUS 仍未知。只读诊断入口默认 dry-run，真实蓝牙
  只能在用户新批准后由本人操作，固定匿名枚举；不向手机写 P2P 参数。
  [反向离线实现与边界](ns-review/NATIVE-SEND-OFFLINE.md)。
- LocalSend 原架构可复用：独立 transport/peer generation 与独立发现和身份，
  同名跨协议不得合并或 fallback。既有产品路径尚未集成，NS-02～NS-06 仍未通过。

## 正式任务与九验收

| 验收 | 状态 | 理由 |
|---|---|---|
| A01 荣耀原生双入口发现 | BLOCKED | 一次真实发现有正向证据；入口、面板及重复性未完整 |
| A02 不同网络双向 | BLOCKED | 无真实完成文件 |
| A03 无路由器双向 | BLOCKED | 无真实完成文件 |
| A04 自动组网 | BLOCKED | 精确 AP 协商及初始认证失败；正规 P2P 未实测 |
| A05 自动恢复 | BLOCKED | 旧实验多次回滚核验；真实 P2P/多网/VPN/休眠矩阵未通过 |
| A06 零额外软件/零账号 | BLOCKED | 已使用原生系统入口，但未完成端到端传输 |
| A07 持久可信身份 | BLOCKED | 临时 BLE/TLS 人工会话策略不是持久身份证明 |
| A08 LocalSend 无回退 | BLOCKED | 既有路径未改；真实双协议并行未集成/验收 |
| A09 GNOME/Wayland 稳定低功耗 | BLOCKED | 无产品集成和功耗/升级回归 |

本次最新 main 衍生的脱敏审查快照已离线 release 编译全部实验二进制、Rust 101 项
离线回归（包括真实本机双向私有 TLS 回环）和 Python 全集 178+24 项 unittest
执行通过（包括私有模拟 DBus/IPC、合成故障流程，不等于独立物理硬件测试；
部分测试可能重用场景）。五个实验入口默认 dry-run 均通过。审查方应独立复核。
真实文件接收/发送均尚未成功；正式 NS-01 和 A01～A09 不得标 PASS。
从任务书继续；先一次性完整审查与修正，不重复无判别力的用户试验。

### NS-01 独立复核 · review5（仅审查）
已在本机 review3 隔离导入及原分支 DEB 清单副本复现客户端缺少 owned_p2p 依赖。
已消除特权 IE 解析器的外部依赖。stock 2.11 的空 BSS 和空站表报文原先在控制层被误拒，
现仅接受已校验凭据的三种精确查询空结果。STA-NEXT 失败不再证明没有其他客户端。
新预检逐文件核对安装清单与审查源码，两机旧包均不可用。没有安装或启动新包。

数据面保留默认 UnixStream；新增仅测试用 memory-loopback，在禁止套接字的环境用有界内存字节流执行相同 OpenSSL/WSS/HTTPS 互操作用例。
增加 1 MiB + 37 字节跨块回环，接收按归档复用零化缓冲区，严格检查 HTTP 行尾及长度，两向均在阻塞读取后复查取消。没有变更真实设备信任要求。

组网事件复核 GO device 与频率，STATUS 独立核对 BSSID。首帧前设置接收端凭据，L2 结束采用 D/X 双向确认，独立 stop-post 成功仍可回滚，但不足以证明测量通过。GO 预留 10 秒让客户端完成 4 秒观察；不足即失败。恢复基线连续匹配至少 1 秒再记录 restored。80/150 秒上限不变。

观察线程停止后显式切换非阻塞模式再排空 netlink 队列，测试覆盖空队列和迟到的新接口。详见 [review5 审计与集中验证门槛](NATIVE-SHARE-ACCEPTANCE.md)。

### 手机发往电脑 · 接收链路复核

本机已安装 review5，28 个 helper 文件内容与审查树相符。用户报告的 SERVICE_MISSING_OR_AMBIGUOUS 出现在反向 STATUS 读取前，无法判断手机发送能力。未更改特权包，未连接手机或启动无线测量。

- Python 超时模式会使交接的连接携带 O_NONBLOCK。合成测试在修复前复现，现移交前和 Rust 接收后均恢复阻塞模式，保留独立超时；发送失败也关闭本地副本。回滚只读核对不再改写未验证的清理结果。无法确认目录持久化时不输出试验成功。
- 复现 ZIP 本地头文件名与中央目录不一致时仍发送成功状态。现核对两处名称、压缩方法、标志、数据范围及流式描述符。矛盾名称和损坏描述符均不落盘、不回成功。普通 ZIP 和类似 Android ZipOutputStream 的非寻址分块传输均通过。
- 离线 release 编译通过。原 G6 合成 PNG 275 B，先核对固定 SHA-256，再经真实 TLS/WSS/HTTPS 内存通道收发、原子提交和逐字节比对通过。含此用例的内存通道测试 99/99（排除四项系统 IPC），tests/test_native*.py 26/26。默认 Rust 85/102，另 17 项 EPERM，含修改后的真实 SCM_RIGHTS 测试。此前主机安装脚本的结果不能替代本轮复验。
- 专项复现时将 NS01_G6_FIXTURE 指向已知合成 PNG，在仓库根目录运行
  `cargo test --offline --locked --manifest-path docs/ns-review/p2p-rust/Cargo.toml --features memory-loopback --test native_send -- --ignored --exact g6_phone_fixture_round_trip`。不提交 PNG 或本机路径。
- 尚缺真实系统 IPC 复验、两机 L2 校准、独立恢复证明与手机端点认证。G13 根因没有进一步实机证据，A01～A09 仍全部 BLOCKED。
