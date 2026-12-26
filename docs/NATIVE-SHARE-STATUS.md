# 原生近场互传开发状态
2026-12-26；基线 d73694d49bf2dba0e1de75c469adf635aa9d7a1d。仅 NS-01 隔离开发，无运行产品变更。

**NS-01 BLOCKED：荣耀手机首次原生发现已有用户报告，真实文件接收尚未实测。** 同 Wi-Fi、不同网络、无路由器三种条件的实际接收均为 0 轮；未证明兼容或不兼容。NS-02～NS-06 未启动，A01～A09 全部 BLOCKED。禁止正式发布。现有 LocalSend 功能保持不动。

## lbg 与上游
Ubuntu 26.04.1 / GNOME 50.1、7.0.0-56、BlueZ 5.85、NM 1.54.3、iwlwifi。hci0 导出 Adapter1、GattManager1、LEAdvertisingManager1。驱动列出 managed、P2P-client/GO、P2P-device 可各有一项；不代表已经测出可保持基础网络。现用一条 Wi-Fi、两条外部管理隧道；本次不切网或采集第三方通信。原检出 detached 378bc0e，干净；按最新远端 main 隔离建树。

[Tinnci/cattysend 固定提交](https://github.com/Tinnci/cattysend/tree/c0b2c757279c051c8f1ecc408462ac5a2d53dd8b)，MIT。审查 crates/cattysend-core/src/{ble/server.rs,workflow/receiver.rs,transfer/receiver_client.rs,wifi/p2p_receiver.rs}、daemon 和 CLI：上游 daemon 默认自动接受、默认品牌非 Linux、先连网再确认、失败清理不完整、接收端跳过 TLS 证书验证；主 Wi-Fi 可能被切换。不可原样用作真实接收器。CLI 和 daemon 消息格式也不一致。未复制 Rust 核心到产品。无证据表明需要或允许模拟私有身份。

## 发现阶段入口（不是文件接收器）
先运行 `/usr/bin/python3 scripts/native-share-discovery-probe.py`，默认离线检查不接触蓝牙。手机在场时从系统相册与文件管理器分别打开原生荣耀分享，再在 lbg 运行同一命令加 `--advertise`。只查看列表，不选择或发送；记录是否出现 **lbg-NS01**、时间及原生入口。90 秒内自动撤销，也可 Ctrl+C。不得在他人设备上试验。脚本不扫描、不连接手机、不开启蓝牙，不修改系统或组网。没有实验性扫描响应的 BlueZ 可能忽略名称字段；注册成功亦不证明名称被发送、手机可见或原生传输成功。无结果不能据此断定不兼容。

下一步：取得荣耀型号、MagicOS 和两入口发现结果。若可见，再构建可在组网前逐次确认、限定真实直连接口、使用正常协议认证、可信文件限额、超时回收与网络恢复的实验接收器；当前未提供下载端口。仅传送双方已知 SHA-256 的合成 PNG 与随机文件。记录发送/接收大小及哈希、数据链路和清理；在场确认且能恢复原网后验证不同网络和整机离线。未实证不启动集成，无权限变更、无发行包。

## 独立接收安全复核

详见 [接收审计与离线门控](ns-review/NS01-RECEIVER-REVIEW.md)。公开参考实现的 BLE ECDH 未独立认证、AES-CTR 无认证标签、TLS 跳过证书校验，未将来源及文件清单绑定至可信会话。发现即使通过，也不能直接使用不安全的真实接收端。离线门控只有合成前置条件测试，不能认定 A07 或真实文件接收。后续寻求公开、正规、可验证身份与完整性的协议方式，不将现有参考实现的局限等同于荣耀原生协议全部能力。

BlueZ 官方 5.85 [API 文档](https://github.com/bluez/bluez/blob/5.85/doc/org.bluez.LEAdvertisement.rst) 将分离扫描响应 ServiceData 明确列为实验属性；正式 LocalName 属性是常规蓝牙名字，并非该协议规定的 0xFFFF 数据格式。lbg 管理器只读查询确认 Powered=true、12 个广播实例（查询时活动 0），支持 1M/2M/Coded 和 local-name，最大广播与扫描响应长度 251。此能力不证明 MTA Legacy 扫描响应可用。若未传出正确名字须把发现结果标为未裁决，不能把普通名称当原生分享证明。不调整实验配置。

## 2026-12-26 首次真实荣耀发现
- 17:01 JST（08:01 UTC）用户确认手机准备。lbg 运行 `timeout --signal=TERM --kill-after=8s 105s /usr/bin/python3 -u scripts/native-share-discovery-probe.py --advertise`，BlueZ RegisterAdvertisement 成功。
- 17:02:01 用户报告暂未发现；17:02:06、17:02:09 用户先后回复“看到了”“现在有了”。直接证据为用户从真实手机原生分享列表观察到设备，并非 CatShare / LocalSend。待补充截图中的设备名、机型、MagicOS、分享入口及当时网络条件。发现耗时不能由聊天时间精确算出。
- 这是原生发现阶段的重要正向结果；A01 仍为 BLOCKED（相册与文件管理器两入口、正确设备名、10轮及无面板状态未完整归档）。A02～A09 无通过证据。该探针不提供 GATT、组网或文件接收，不能点选发送。
- 后续实验需要独立可验证的对端身份来源、认证文件清单及绑定下载端点，先确认资源隔离及用户同意再决定实际接收。未证明可验证认证前不开放文件入口。

### 发现证据补充
用户确认目标机型 **荣耀 Magic6**。负责人在私聊原始截图中目视核验系统“分享 1 项”页面附近设备区域明确显示 `lbg-NS01`；界面另见系统“一碰传”“发现安卓及苹果设备”说明。2026-12-26 08:02 UTC（17:02 JST）聊天记录与广播窗口吻合。截图包含隐私内容，不随仓库提交。MagicOS 版本及具体文件入口仍待补，尚不代表双入口、身份验证或实际传输通过。

### 下一阶段 GATT 拒绝观察（未启动）
先执行 `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 tests/test_native_share_observer.py`（2/2 已通过）。离线确认状态机：`rustc --test docs/ns-review/session.rs -o /tmp/lbg-ns01-session-tests && /tmp/lbg-ns01-session-tests`（7/7 已通过；合成状态，不调用实际网络）。状态机和 gate.rs 均无产品入口。

只有用户明确同意一次测试并准备合成无隐私文件后，由负责人在 lbg 隔离工作树执行：
```sh
timeout --signal=TERM --kill-after=15s 110s env PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -u scripts/native-share-gatt-observer.py --observe
```
出现 Observer ready 后在荣耀原生分享中点击 lbg-NS01 一次，预期失败；无需改变手机网络、账号、系统配置。观察器仅注册公开 STATUS 读取特征，任何读取均返回 NotPermitted；没有 P2P 写入特征，不提供公钥、设备地址或组网数据，不采集对端参数。仅报告布尔 status_read_seen / explicit_cleanup，不得把 status_read_seen=true 解释为认证、协商或传输完成。90秒超时、Ctrl+C 或连接释放注销自身对象，事后核对蓝牙广告和原网络是否恢复。若无 STATUS 访问不能排除手机需要完整服务发现；不得为了得到正向结果而解除拒绝门控。

正向 GATT 证据只允许继续调查公开认证路径。接收与九项验收仍 BLOCKED，不发布。

首次广播清理补证：退出码 0；08:03:30 UTC 负责人核查进程已退出、BlueZ ActiveInstances=0。未启动 GATT/组网或进行接收。

## 第二轮真实 GATT 拒绝观察
2026-12-26 08:05 UTC 观察器报告 Observer ready。08:06:16 UTC 用户点击原生分享设备后报告发送失败；负责人目视核验私聊截图显示灵动岛“荣耀Magic6 已断开 蓝牙设备”。进程退出码0，`status_read_seen=false`、`explicit_cleanup=true`；08:07:07 UTC 核查探针进程退出且 BlueZ ActiveInstances=0。证据表明用户操作后有蓝牙连接/断开迹象，但不能归因于 STATUS 读取；未取得任何握手、认证或文件传输证据。不公开截图。

### 第三轮设计（未启动）
固定参考 cattysend 的 `ble/server.rs` 公开服务 9955、STATUS 9954（read）、P2P 9953（write / write-without-response）。它的客户端先发现服务再查找和读 STATUS；CatShare 公开 `P2pSenderService.kt:413–424` 先检查两个特征都存在才读取 STATUS，因此第二轮缺 P2P 可能导致提前退出，不能断定荣耀行为相同。第三轮仅补齐 cattysend GATT 服务形状，名称改为 `lbg-NS01-G2` 且发送方随机标识更新，以降低旧广告缓存混淆（不能证明系统 GATT 缓存已刷新）。不更改系统配置、不清手机配对或缓存、不抓包。

脚本 --full-shape 是独立模式。STATUS 读取仍拒绝；P2P WriteValue 的 D-Bus 形参直接丢弃，不检查、解析、存储、复制或打印值或选项，只记录是否被调用并拒绝。无响应写入在 BLE 层未必向手机报告拒绝，但脚本不产生任何组网、握手或收件。没有公钥、密码交换、下载端口或第三方流量采集。

离线测试更新为4/4，验证服务结构、P2P 拒绝处理不触碰合成载荷、名字字段、原 STATUS 拒绝；仍不是实机验收。
下一轮经用户明确同意才运行（同一合成无隐私文件、只点击新名字一次、预期发送失败）：
```sh
timeout --signal=TERM --kill-after=15s 110s env PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -u scripts/native-share-gatt-observer.py --observe --full-shape
```
仅观察 status_read_seen、p2p_write_seen、explicit_cleanup；结束确认无残留及网络未切换。若仍失败则记录，不擅自开启更宽权限或提供秘密字段。

## 第三轮真实 GATT STATUS 访问突破
2026-12-26 08:09 UTC，负责人运行 commit 4b3ee32 的完整形状拒绝观察器，用户点击新标签 lbg-NS01-G2 后观察器报告 `status_read_seen=true`；08:09:19 UTC 用户反馈发送失败，符合主动拒绝设计。证明目标荣耀 Magic6 的原生分享客户端实际访问公开 MTA STATUS 9954 特征，支持继续研究协议。未返回状态内容，不涉及公钥协商、P2P 或数据传输；不推断完整兼容。

负责人尝试提前中断，工具返回 exit137（异常终止），未捕获 P2P 终值及显式 GATT 注销结果；08:09:44 UTC 核查无探针进程、BlueZ ActiveInstances=0。广告和进程已清，不能声称显式 GATT 清理验证通过。D-Bus 所有者退出通常清理对象，但本轮未独立证实。后续等待90秒正常退出记录完整结果。

### STATUS 公共状态结构模型（离线）
上游 Rust DeviceInfo 和 CatShare Kotlin DeviceInfo 均需要 state、mac；key 使用 P-256 SPKI DER Base64，CatShare 的 key 缺失/空可能触发明文回退，不允许。mac 预期真实本机 Wi-Fi 接口地址（cattysend receiver.rs 从指定接口读取；回退占位不可作为真实身份），catShare 可选且本次不冒用其版本。即使真实本机地址也不等于可验证身份，不能据此通过 A07。未获得用户明确允许向手机披露本机真实无线接口 MAC 前，禁止返回 DeviceInfo；不替换为伪造地址或空字符串。

新增 docs/ns-review/status-model 独立 Rust crate（不加入产品、无 CLI/网络/设备读取）。复用已有 OpenSSL、serde_json 版本，使用真实随机 P-256 生成 SPKI 公钥，立即丢弃临时私钥以确保此观察用途无法派生会话或解密后续数据；仅返回公开 JSON，地址必须由独立可信来源验证且确认披露，模型本身不访问真实地址。合成测试 3/3：缺披露/地址拒绝、非法/占位拒绝、新鲜合法 EC 公钥和字段结构。命令：`CARGO_TARGET_DIR=/tmp/lbg-ns01-status-build cargo test --offline --locked --manifest-path docs/ns-review/status-model/Cargo.toml`。下一步若用户明确同意真实本机地址披露及手机可能发起 P2P 写入，只考虑短时固定状态 JSON 分段只读，拒绝全部 P2P 写入；不读取其参数、不派生共享密钥、不认证、不组网。需另行核对该接口地址实际所属与披露范围，之后仍需正规安全身份绑定方案才能开启接收。未授权时保持拒绝式探针。

### 第四轮公共 STATUS 响应观察（待明确授权，未实际启动）
独立 Rust 模型通过后，现有 Python/BlueZ 观察器新增隔离可选模式，使用本机已有 python3-cryptography 的 P-256/SPKI 实现，无需编译或运行服务。默认仍 dry-run；仅同时指定全部三个操作/披露参数及 full-shape 才返回公开状态。一次运行内生成一次新公钥，立即释放临时私钥，不序列化私钥、不建立密钥协议；返回固定 JSON，由 BlueZ 负责 ATT MTU 分帧，按 ReadValue 的 offset 返回剩余字节，越界返回 InvalidOffset。P2P 字节/选项绝不处理、存储或打印，所有 P2P 写入拒绝。

仅在明确授权后，通过只读 nmcli 查询唯一 connected Wi-Fi 接口，核对 sysfs 无线设备，再读取真实当前接口地址到内存；不打印具体 MAC、不在命令行传递、不写入磁盘，不修改网卡。**在最多90秒窗口内，不仅目标荣耀手机，任何成功连接的附近设备都可能读取该真实 Wi-Fi MAC 与本轮公钥。** 本机没有通过公开身份认证来限制读取者，不能保证只向手机披露；未经单独、明确的用户同意不得运行。合成无隐私文件，手机只点新名称 `lbg-NS01-G3` 一次，预期传输失败；P2P 仅计数/有无，不解析、不组网、不接收。

取得明确许可后执行：
```sh
timeout --signal=TERM --kill-after=15s 110s env PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -u scripts/native-share-gatt-observer.py --observe --full-shape --publish-status --allow-local-wifi-mac-disclosure
```
等90秒自然结束，核对三个布尔、退出码及蓝牙/网络资源；不要提前强杀。离线测试 7/7 通过（包含缺授权退出、真实公钥类型、同轮固定状态分段及拒绝），不是实机证据。

### 正规身份绑定资料复核
[荣耀官方用户指南](https://www.honor.com/global/support/content/en-us15885817/) 说明通过 Bluetooth 发现和 Wi-Fi Direct 传文件，但不提供第三方身份绑定或证书规范。[HONOR DV SDK](https://developer.honor.com/cn/doc/guides/100844) 的公开定位是外设 Camera 硬件能力共享；[鉴权开发流程](https://developer.honor.com/doc/guides/100847) 依赖 IOT SDK 等体系，Camera 场景还注册设备云。不能把这个 SDK 当成无账户的荣耀原生分享协议或身份凭据。查到的官方公开资料未给出原生分享跨 BLE/直连/TLS 的可信绑定方式。继续寻找正规无账户认证规范，例如经过手机原生界面确认的短码/指纹绑定或官方可验证签名；未实测手机真正支持之前不得假设存在，不能替换自签名证书校验或降低 A07 门槛。

## 第四轮真实 STATUS 响应及 P2P 特征调用
2026-12-26 08:14 UTC，负责人在用户明确同意真实本机 Wi-Fi MAC 短时披露后运行 commit 96f7462 的 G3 观察器。Observer ready 后记录 `status_read_seen=true` 和 `p2p_write_seen=true`。自然退出0，两项终值仍为true、`explicit_cleanup=true`；08:15:07 UTC 核查无探针进程、BlueZ ActiveInstances=0。此次 STATUS 成功提供本机公开状态结构；荣耀 Magic6 原生客户端继续调用公开 P2P 写入特征，证明了协议阶段进一步吻合。P2P 写入被全部拒绝，参数未读取/解析/保存，不能由此证明其提供的是哪种加密、任何身份认证、网络组建或文件完整性。无真实地址/请求内容/密钥入仓。原生接收仍0轮。

### 独立 Rust 安全基础模型（不运行产品）
status-model 新增 `request.rs`：只接受最多4KiB 的合成 JSON，严格检查公开已知字段、重复/未知/错误类型、长度/端口、P-256 SPKI 公钥、三个数据字段的规范 Base64 形状；检查密文字段时不解码数据、不解密、不输出值。唯一可能的正向分类 `UnauthenticatedEncoding`（仅外形符合，不能视为加密或真实性）。未连接 GATT 或真实输入；未知字段保守拒绝，不解释具体名称。若以后确需验证真实 P2P 外形，应独立评估是否值得：需获得用户对近场短时真实外层请求内存解析的明确许可（可能携带加密或未加密临时网络信息，不输出值、不解密、不连接），仅匿名枚举结果，不保存；即便符合预期也不能证明加密或身份，当前先不重复打扰用户。

`binding.rs` 为独立合成安全合同，**不是已知 MTA 兼容协议**：在测试中生成两份 P-256 临时密钥验证 ECDH 共享秘密一致；使用独立信任的签名身份验证固定域分隔 transcript（一次性随机挑战、双方临时公钥摘要、独立验证的 TLS 证书 SHA-256、已认证文件清单 SHA-256）。缺可信公钥、用户对准确请求许可、证书/签名/摘要不匹配、过期或重放全部失败；一次性挑战无论通过还是失败均消费。测试只注入合成可信输入，不获取手机身份、不协商真实密钥、不提供传输入口、不放松 TLS 校验。该模型不证明手机存在可用签名/可信证书绑定，不实现实际记录 AEAD/KDF、文件校验或连接恢复；未来必须基于被验证的真实协议规范实现，不能把合成合同强加给手机。无可验证持久身份时每次确认也不能代替传输端点认证完整性；A07 继续 BLOCKED。

编译及测试：`CARGO_TARGET_DIR=/tmp/lbg-ns01-status-build cargo test --offline --locked --manifest-path docs/ns-review/status-model/Cargo.toml`，9/9 通过（状态3、结构分类3、合成身份合同3）。仅离线开发，不启动广播、不接收文件、未进入 NS-02 正式集成。

## 无线生命周期独立复核
lbg 只读核验（未启动扫描或切换连接）：NM 1.54.3 的 managed Wi-Fi P2P DeviceType=30，State=30（Disconnected），导出 StartFind/StopFind、Peers、PeerAdded/Removed、StateChanged；STA 类型2。BlueZ 已启用，管理器提供正式注册/注销接口。无线驱动声明的并发能力不能替代实际并行测试。NM 权限有 network-control / 修改连接权限不等于用户授权。本轮后 lbg 执行环境断开，纯离线模型转到云端独立检出开发分支，不使用云端当作真实无线验收。

后续实际执行前必须建立可验证的跨 BLE / Wi-Fi / TLS 会话身份和完整性证据，区分真正 Wi-Fi Direct 与普通临时 AP，绝不默认主 STA 切换。当前单 STA 情形，若手机仅提供临时普通 AP，可能影响现网；需独立第二个物理无线适配器或明确本地用户授权。即便独立 P2P 设备也可能因射频并发影响现网，必须先保证独立控制链或本地恢复。

候选 API（均未实测激活）：[NM Wi-Fi P2P](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Device.WifiP2P.html)、[AddAndActivateConnection2](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/gdbus-org.freedesktop.NetworkManager.html)、[wifi-p2p 配置](https://networkmanager.dev/docs/api/latest/settings-wifi-p2p.html)。优先分配唯一临时连接 persist=volatile、bind-activation=dbus-client，持有自己的总线 owner。默认不抢占路由/DNS、autoconnect=false、never-default=true、ignore-auto-dns=true；必须验证真实 peer 与目标路由、绑定自有 P2P 接口/地址，不使用现网或 VPN 作数据路由，不提升权限。StartFind 是设备级操作，只有能证明独占搜索生命周期时可发起并停止；既有扫描或所有权不明确则 BLOCKED，不能停止别人的扫描。仅按自己成功创建的对象/本次 bus owner 去回收，监听原 STA/VPN 活跃对象及路由/DNS 状态摘要，原网络变化则中止。失败、取消、超时、崩溃和 NM D-Bus owner 变化均要独立证明回收；不能对旧路径盲目操作，不执行整机 Disconnect、全局网络/防火墙开关或重启。实际连接能力、GO/PSK 与认证方式仍未证实。

新增独立 docs/ns-review/network_lifecycle.py 与测试：纯合成状态机模拟安全门槛、独占搜索、异步激活、取消后迟到的创建结果、仅自有对象注销、重复事件、已有连接保护、超时和 D-Bus owner 失效，以及复核网络恢复后才认定完成。云端 PYTHONDONTWRITEBYTECODE=1 python3 docs/ns-review/test_network_lifecycle.py 10/10 通过；没有实际 D-Bus、接口或网络修改。实际无线生命周期仍 BLOCKED。

身份区分：每次手工确认只授权具体已认证的临时请求；在未验证设备的持久身份时不得跨会话自动接收。公开 MTA 参考实现当前没有可核实的独立可信 BLE→TLS 身份绑定，故不能用手工同意替代链路认证，也不能通过 A07。正式接收和集成仍待证实。

## 原生协议与 LocalSend 并列：独立路由契约
用户补充需要中转站内两协议并列兼容、可向其他手机发文件；不把其他手机品牌的结果替代荣耀实测。本阶段不改已安装产品或 main，不加入运行时。NS-01 三拓扑真实传输未获证，正式 NS-02～NS-06 集成仍需等待。

QA 核读 main d73694d 的入口：
- transfer/src/main.rs 的 State::event、Snapshot、Respond、Send、reserve（4并发）、destination、open_receipt、TakeReceived；send_worker 目前调用 app/transfer_worker.py 的 LocalSendClient，未来拆成明确适配器。receive.rs 的 daily_directory/save_daily/filename/parse_files、安全暂存/清理复用为中立层，LocalSend listen/discover/健康状态保留独立。
- app/drop_hub_flow.py 的 _start_transfer/_dispatch/_job_update 当前要求 device.protocol 的 HTTPS 值；不能把原有 protocol 字段改作适配器 ID。旧 send_direct 只用于 LocalSend，原生失败不自动回落或模糊重发。app/transfer_service.py discover/remember/preferences 需要独立适配器健康和协议作用域的已认证身份，不以 alias、MAC 或 IP 建立信任。
- extension/island/providers/transfer.js transferCard/update/respond 复用确认、拒绝、取消、锁屏、完成双按钮；阶段区分发现、建链、等待确认、传输、校验、网络恢复，未知字节不伪造百分比。保持同一服务进程、添加协议标签和状态，手输 IP 只用于 LocalSend。
- 后续手机发送矩阵按真实机型/OS/入口逐项记录：荣耀 Magic6 发送/接收优先，其他安卓品牌需各自验证双向、同/不同/无路由器三拓扑 SHA、用户确认及恢复。不可基于同名设备或公共联盟标签宣称互通。

独立 Rust transport.rs 已编译测试，采用 TransportId::LocalSendV2 / NativeNearField、ScopedPeer (transport, peer)、发现 generation、分别的 Mode/Availability、发送接收能力和身份等级。同名甚至同 scoped_id 的跨协议记录不合并，旧 generation 不重定向，显式解析只路由到对应 worker（未调用任何 worker）。原生实际验收常量 false，设置声称 Ready 也只能 Disabled；LocalSend 测试仍可解析 LocalSend worker。设备投影保留 LocalSend 的 protocol=https，native 只给 transport_id，不伪造 HTTPS；未可用原生投影不提供可发送/接收能力。自动接收必须 explicit trust 且 PersistentVerified、Smart、Ready；SessionVerified 不允许自动接收。这里的身份枚举只是接口合同，尚无真实验证器，不是信任授权。模型 5 个新增测试，Rust 总体14/14 通过。正式运行路径、安装更新、双协议真实并行和九项验收仍未达到。

## 第五轮 G4 P2P 外形分类观察（尚未运行）
为了用一次试验区分荣耀原生写入是否符合参考 MTA 外层结构，纳入 protocol 组独立 Rust 核心 docs/ns-review/p2p-rust（固定依赖/锁，14/14 测试：11 纯合成核心、3 stdin framing）。包含真实临时 P-256 公钥检查、显式许可门控、4KiB 最大请求、借用外层 JSON、拒绝未知/重复字段、只返回固定枚举及 public_key_present/public_key_valid/ciphertext_shape/unknown_fields 四个布尔。不回传字段名、值、地址、端口或出错字符串；false 也可能只是格式解析失败，不能据此证明不存在扩展。ShapeOnlyRejected 表示外形相符仍然拒绝，不证明实际加密、防重放、对端身份或任何受信任扩展。

新增 G4 可选观察器模式，默认不启用，必须另外明确允许真实请求外层观察及本机 Wi-Fi MAC 披露。父进程在无线注册前预启动固定 Rust 子进程，使用单向匿名管道、空环境、禁 core dump、一次写入不超过4KiB；传递本轮公开 DER 和请求外层。回调不解析 JSON、不检查设备选项，唯一一次非阻塞写入，立即抛出 NotPermitted，后续全部拒绝，不累积或拼接；Rust 私有输入使用 Zeroizing 处理、没有解密/网络入口，退出前关闭管道并限2秒等待，日志只显示受控输出和清理。D-Bus/BlueZ/Python/内核传输自身不可避免有临时内存副本，不能保证所有底层副本即时零化；不会主动保留、打印、写文件、上传或解密真实参数。若手机 GATT 使用多段写入，第一段分类失败不能证明完整结构不兼容。任何格式均不授权网络连接。

**第5轮必须取得单独明确用户许可：** 同意最多90秒内任何成功连接的附近设备可能读取本机真实 Wi-Fi MAC 与一次性公开密钥；同意对一次原生发送产生的 P2P 请求外层进行短时有界内存分类（其可能包含无线临时口令及网络地址），只报告上述匿名布尔/枚举，不保留、不解密、不联网。使用合成无隐私文件点击新名称 lbg-NS01-G4 一次，预期发送失败。未同意时不运行。

准备（本机已构建/验证）：
```sh
CARGO_TARGET_DIR=/tmp/lbg-ns01-g4-build cargo test --offline --locked --manifest-path docs/ns-review/p2p-rust/Cargo.toml
CARGO_TARGET_DIR=/tmp/lbg-ns01-g4-build cargo build --release --offline --locked --manifest-path docs/ns-review/p2p-rust/Cargo.toml
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 tests/test_native_share_observer.py
```
观察器合成测试10/10通过（真实子进程管道、单次、超限、拒绝、缺额外授权阻塞），未使用真实手机或无线。取得明确许可后由负责人执行（自然结束，不提前强杀）：
```sh
timeout --signal=TERM --kill-after=15s 110s env PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -u scripts/native-share-gatt-observer.py --observe --full-shape --publish-status --allow-local-wifi-mac-disclosure --classify-request-shape --allow-request-shape-observation
```
不变更配置，不组网，不接收。结束核对输出、进程、广告清理及原网络。若证实已知字段形状仍没有可验证独立身份/签名/证书绑定，不能把后续真实接收当作已解锁，必须正规认证证据；未知字段也不能视为认证支持。

## 第五轮 G4 实机结果及阻塞定位
2026-12-26 17:35 JST（08:35 UTC）首次尝试因 lbg WLAN 禁用而退出，未披露地址。17:37 JST 用户手动开启无线并保留有线，负责人重启获授权的 c4ef505 观察器并 READY；17:38:49 JST 用户报告发送失败。观察器自然退出0，STATUS/P2P 两项均 true，shape_result=FormatRejected，ciphertext_shape=false，public_key_present=false，public_key_valid=false，unknown_fields=false，explicit_cleanup=true。08:39:40 UTC 核查无探针进程、ActiveInstances=0、有线与Wi-Fi connected、P2P disconnected。此轮仅证明荣耀原生真实写入的首个交付给观察器的请求没有通过严格参考外层结构，未记录请求原文、字段内容、长度、选项或地址，不能回溯重判。尤其四个 false 可能是解析提前失败的默认值，不证明没有密文、公钥或扩展。

### 编码与分段定位
- 固定 cattysend 发送端 crates/cattysend-core/src/ble/client.rs：返回 STATUS 转 JSON，构造 P2pInfo，serde_json 序列化后一次 API WriteType::WithResponse；看不到显式应用层长度前缀或自行组装分段。接收端处理完整 JSON。底层 btleplug/驱动仍可执行 ATT 长写。
- 固定 CatShare 发送端 services/P2pSenderService.kt:413–449：请求 MTU512 后读 STATUS，Kotlin 序列化 P2pInfo 为 UTF-8 JSON，再把 DataByteArray 交给 Nordic BLE client 1.3.1 write；未见应用层前缀。不能由 API 一次调用推断每个 ATT 包或荣耀实现相同。
- BlueZ 5.85 官方 [gatt-server.c](https://github.com/bluez/bluez/blob/5.85/src/shared/gatt-server.c) 的 prep_write_cb/store_prep_data/exec_next_prep_write：Prepare 检查可以是空值，连续同属性 offset 在服务端聚合，Execute 将聚合后数据转交属性；[gatt-database.c](https://github.com/bluez/bluez/blob/5.85/src/gatt-database.c) 的 chrc_write_cb/append_options：仅特定条件下发送预授权 WriteValue，公开 offset、prepare-authorize、mtu 等选项。本探针未声明 authorize，标准连续长写理论上主要收到聚合后值；因此不能简单把 FormatRejected 一概归因于 ATT 分段。应用层分段、不同编码、转义字符串、JSON字段类型或版本差异均未排除。当前形状含 write-without-response 时 BlueZ 可能先给 ATT 层成功结果，D-Bus 回调仍拒绝且本探针绝不处理组网；不能宣称手机收到明确 ATT 拒绝。
- 下一步若确要诊断，可仅增加固定的首帧分类（空/超限、非UTF8、无对象开头、JSON EOF、语法错误、完整对象）及匿名 prepare-authorization/非零 offset/MTU边界布尔，不记录具体数据、数值、地址或未知字段名。不累计片段、不模拟认证或主动回应任何写入。新增 classify_framing 仅 Rust 离线模型，16/16 合成核心与 CLI 测试通过；未接入活体探针，不要求用户再操作。即使完整JSON或外部认证字段存在，也不能证明可靠身份绑定。现有实验已经证实发现→STATUS→P2P调用，反复观察不能解决安全协议来源问题。
- 此后真正进入收发需要一条正规、目标荣耀支持、可验证的一次性认证路径及安全无线参数/传输端点绑定规范；如果官方无公开路径、无法进行对照的授权测试，则 NS-01 保持 BLOCKED。优先同厂家支持确认原生离线互传协议的公开文档、合法授权 SDK 或可验证的互操作测试条件；不能用私有身份模拟、关闭证书校验、用户明文口令交换或额外手机软件改变目标。现有正式 LocalSend 保留，双协议实验不接运行时。

## 第三参考实现 mtapy 与 G5 诊断准备（未运行）
[mtapy/官方资料独立审计](ns-review/NS01-MTAPY-AUDIT.md) 证实 GPL-3.0 的公开 macOS 参考实现存在未定义 JSON 前导字节的处理启发式，是 G4 分类失败的具体新假说，但未提供荣耀实证，而且固定IV无认证、TLS完全跳过校验、可能记录口令、反向发送未实现，不能复制或实际使用。

G5 保持前三轮已经实证的完整 GATT shape (read STATUS + P2P write/write-without-response) 与 G4 许可、相同一次匿名管道、4KiB上限、不累积片段和全部拒绝。只添加首个回调明确匿名元数据类别 write_type=request/command/reliable/unknown、prepare_authorize=true/false、write_offset=absent/zero/nonzero；不记录真实 device、地址、MTU、偏移数值、字节长度或载荷。Rust 诊断区分 NotUtf8 / JsonIncomplete / JsonMalformed / JsonNonObject / JsonObjectSchemaMismatch / JsonObjectReferenceShape 等；可在≤16字节前导后出现完整JSON时仅注明 prefixed_json_candidate=true，尾部字段类型检查只返回布尔，原始请求始终拒绝。这些结果不能视为接受前缀、实际加密、身份认证或传输。key_member_present 表示键存在，即使值为null；各布尔仍受语法解析与类型限制，有些false代表无法确认。

Rust核心及CLI/ATT等30/30、实际子进程合成Python12/12通过，已编译新二进制。只在负责人审阅且目标用户再次明确同意本机无线MAC短时披露及一次外层内存分类（可能包含临时口令/地址，不记录/解密/组网，底层副本不可保证全部即时清零）后可执行：
```sh
timeout --signal=TERM --kill-after=15s 110s env PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -u scripts/native-share-gatt-observer.py --observe --full-shape --publish-status --allow-local-wifi-mac-disclosure --classify-request-shape --allow-request-shape-observation --diagnose-framing
```
新名称 lbg-NS01-G5，合成文件点击一次，预期失败。保持 GATT flags 不变；不以 write-only 或 authorize 同时引入额外变量，不更改系统网络。等待自然退出，核对三项元数据/诊断，以及清理与原网络。若用户不愿继续，G4及既有证据已足够确认部分发现/协商能力，不能宣称收件。没有正规跨协议身份认证证据，NS01与A07持续 BLOCKED，不发布。

## 第六轮 G5 实机尝试：无手机握手（2026-12-26 21:54–21:57 JST）
用户明确同意 G5。lbg 系统已清理旧临时工作树，重新在独立 /tmp 目录从远端固定 d0753d5 恢复并使用既有 Rust 缓存 `cargo build --release --offline --locked` 成功构建，dry run 无无线活动。Wi-Fi connected、P2P disconnected。授权探针注册成功并显示 READY，通知用户在原生分享列表点击 lbg-NS01-G5。90秒自然退出0，shape_result=NoCompleteFrame、status_read_seen=false、p2p_write_seen=false、explicit_cleanup=true；12:57:21 UTC 核验无探针或子进程且 ActiveInstances=0。尚未确认手机是否看到/点击；没有实际写回调，因此不能据此判定前导帧、协议不兼容或认证问题。不得将本轮作为格式实证；若用户确认再次测试，须使用新的明确协调窗口。未部署、未发送/接收文件、未组网。

## G5 第二窗口：Magic6 原生客户端交付完整 JSON 对象
2026-12-26 21:58:39 JST 用户要求重试，21:59:39 报告手机发送失败。d568df2 观察器收到 STATUS 读与 P2P 写（各标志 true）；write_type=unknown、prepare_authorize=false、write_offset=absent。自然退出0，diagnostic_stage=JsonObjectSchemaMismatch、key_member_present=true、unknown_fields=true、public_key_valid=false、ciphertext_shape=false、prefixed_json_candidate=false、explicit_cleanup=true。13:00:44 UTC 核实观察器与子进程均已退出、BlueZ ActiveInstances=0、Wi-Fi connected、P2P disconnected。

本次交付的回调无需剥除短前缀即可读作完整 JSON 对象，与当前固定参考 schema 不同。已知 key 成员存在不等于公钥编码/曲线无效；false 仅表示未通过当前严格字符串/规范编码/异于本轮公钥等组合检查。未知成员不等于签名或认证。没有原始字段留存，不解密、不组网、不收件；无法事后重判具体字段。当前证据不支持重复前导帧检查，仍不启用原生收发。

### G5 后离线修正：区分 JSON 表示、临时公钥格式与认证
G5 的借用字符串路径 `serde_json::from_str::<&str>` 遇到合法 JSON 转义也可返回错误，不能据 false 判断实际曲线或认证。新增离线 `key_format`（未接 CLI/GATT）：对单一允许的 key 字段做输入/解码双上限、JSON 字符串语义解码，区分缺失/null/非字符串/不识别、严格规范 Base64 或 URL-safe（允许标准有/无填充），验证 P-256 SPKI 或标准压缩/非压缩 SEC1 公钥点，并用验证后的公钥等价性拒绝本地公钥回显。只返回枚举，不解密、不理解未知字段、不放行任何传输。替代编码均为合成兼容假说；不表示已从实际手机观测。4 项新增合成回归通过，固定 Rust 包累计 34/34。

### G5 误判复现与隔离修正（仅合成输入）
AOSP Android 14 固定版本 [org.json.JSONStringer.string](https://android.googlesource.com/platform/libcore/+/android-14.0.0_r1/json/src/main/java/org/json/JSONStringer.java) 对斜杠采用 JSON 转义。独立合成实验将有效 P-256 SPKI 及标准 Base64 形态的三个随机夹具成员从普通斜杠改为等价的转义斜杠，旧 G5 精确复现手机报告的两个 false、已知 key 与未知成员存在、无前缀和 schema mismatch。这仅是诊断器假阴性的具体反例，不代表 Magic6 实际采用该序列化。原请求从未保存，故无法重判。
- 原 G5 参数与历史分类逻辑保留，不改变已记录语义。新版仅可通过隔离的 `--offline-schema-v2` 读取合成框架，未加入 GATT 观察器、没有无线/网络入口。校验语义 JSON（含转义键）、有界临时 String 包装零化，已知公钥区分 P-256 SPKI/SEC1/无法识别/回显/null/其他类型/缺失；标准 Base64 凭据只验证编码字符、填充、尾位及上限，不解码凭据字节；JSON 库内部临时副本并非全程强制零化。
- 三份公开参考的 P2pInfo 模型均没有可信可核验的证书/签名/nonce 异名规范，因此不凭空猜测候选名称；未知字段一律不解析内容，仅输出匿名 scalar/container/null 存在布尔，未知成员仍然排除标准参考形状。同样拒绝重复已知键（包括 JSON 转义同名键）。输出固定枚举与布尔，无字段名、值、长度、错误原文、未知键名。ReferenceShape 仅表示参考语义形态匹配；不证明精确线格式、密文真实性、持钥或认证。
- 合成回归 44/44（34单元，含7项历史分类器对照；10集成）；包括同语义成对旧/新结果、264项 Base64 界限对照、规范尾位、匿名类别、重复字段。Python实际子进程合成管道13/13，旧 G5 仍得到旧结果，新参数修正该成对夹具，两者都拒绝 schema，不产生任何组网/传输。未安装，未启动无线观察，未读取实际数据。
- **不建议重复手机操作。** 即使新诊断返回 SPKI、Base64、未知字段类型或者恰好已知外层 schema，也不能证明可信身份或完整性。下一步所需正规协议资料及可独立实现的接收数据面见 [NS01-SECURITY-INTERFACE.md](ns-review/NS01-SECURITY-INTERFACE.md)。未获权威规范/可信验证路径，A07/NS-01 保持 BLOCKED。
