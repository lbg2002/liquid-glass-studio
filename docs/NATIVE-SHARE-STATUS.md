# 原生近场互传开发状态
2026-12-26；基线 d73694d49bf2dba0e1de75c469adf635aa9d7a1d。仅 NS-01 隔离开发，无运行产品变更。

**NS-01 BLOCKED：荣耀手机尚未实测。** 同 Wi-Fi、不同网络、无路由器三种条件的实际接收均为 0 轮；未证明兼容或不兼容。NS-02～NS-06 未启动，A01～A09 全部 BLOCKED。禁止正式发布。现有 LocalSend 功能保持不动。

## lbg 与上游
Ubuntu 26.04.1 / GNOME 50.1、7.0.0-56、BlueZ 5.85、NM 1.54.3、iwlwifi。hci0 导出 Adapter1、GattManager1、LEAdvertisingManager1。驱动列出 managed、P2P-client/GO、P2P-device 可各有一项；不代表已经测出可保持基础网络。现用一条 Wi-Fi、两条外部管理隧道；本次不切网或采集第三方通信。原检出 detached 378bc0e，干净；按最新远端 main 隔离建树。

[Tinnci/cattysend 固定提交](https://github.com/Tinnci/cattysend/tree/c0b2c757279c051c8f1ecc408462ac5a2d53dd8b)，MIT。审查 crates/cattysend-core/src/{ble/server.rs,workflow/receiver.rs,transfer/receiver_client.rs,wifi/p2p_receiver.rs}、daemon 和 CLI：上游 daemon 默认自动接受、默认品牌非 Linux、先连网再确认、失败清理不完整、接收端跳过 TLS 证书验证；主 Wi-Fi 可能被切换。不可原样用作真实接收器。CLI 和 daemon 消息格式也不一致。未复制 Rust 核心到产品。无证据表明需要或允许模拟私有身份。

## 发现阶段入口（不是文件接收器）
先运行 `/usr/bin/python3 scripts/native-share-discovery-probe.py`，默认离线检查不接触蓝牙。手机在场时从系统相册与文件管理器分别打开原生荣耀分享，再在 lbg 运行同一命令加 `--advertise`。只查看列表，不选择或发送；记录是否出现 **lbg-NS01**、时间及原生入口。90 秒内自动撤销，也可 Ctrl+C。不得在他人设备上试验。脚本不扫描、不连接手机、不开启蓝牙，不修改系统或组网。没有实验性扫描响应的 BlueZ 可能忽略名称字段；注册成功亦不证明名称被发送、手机可见或原生传输成功。无结果不能据此断定不兼容。

下一步：取得荣耀型号、MagicOS 和两入口发现结果。若可见，再构建可在组网前逐次确认、限定真实直连接口、使用正常协议认证、可信文件限额、超时回收与网络恢复的实验接收器；当前未提供下载端口。仅传送双方已知 SHA-256 的合成 PNG 与随机文件。记录发送/接收大小及哈希、数据链路和清理；在场确认且能恢复原网后验证不同网络和整机离线。未实证不启动集成，无权限变更、无发行包。
