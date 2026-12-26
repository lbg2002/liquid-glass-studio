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
