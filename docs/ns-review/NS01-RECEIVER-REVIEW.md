# NS-01 后续接收可行性评审

结论：BLOCKED（目标荣耀原生手机尚未验证；公开互操作实现没有可核实的跨 BLE/Wi-Fi/TLS 身份绑定）。发现不等于接收。当前禁止启动真实组网/文件接收；不应标记 A07 通过或正式发布。

独立参考：
* [cattysend c0b2c757279c051c8f1ecc408462ac5a2d53dd8b](https://github.com/Tinnci/cattysend/tree/c0b2c757279c051c8f1ecc408462ac5a2d53dd8b), MIT, 2026-11-15。README 为 WIP，docs/IMPLEMENTATION_AUDIT.md 是 CatShare 兼容性表而非荣耀验收。
* [CatShare 034a52b67fd1a5834c9cb3de2656dc244f3c3b3b](https://github.com/kmod-midori/CatShare/tree/034a52b67fd1a5834c9cb3de2656dc244f3c3b3b)，仅作为公共互操作技术参考，不安装、不运行、不作为荣耀替代。README 测试名单小米/OPPO/一加/vivo，无荣耀。README 指 MAC 地址是认证信息之一，但 MAC 本身不是可独立验证身份或加密认证证明。

## 公开实现证据与约束
- cattysend crates/cattysend-core/src/workflow/receiver.rs：默认 Xiaomi；改用真实 Linux 身份 BrandId::Linux=200，不模拟其他厂商。GATT Server 还会主动打开适配器；探针应仅使用已启用适配器并限时结束、卸载自己的服务。
- crates/cattysend-core/src/ble/server.rs、crypto/ble_security.rs、wifi/mod.rs：ECDH 公钥仅交换、无认证签名，AES-CTR 固定 IV 无认证标签，解密失败可回退未验证输入；P2pInfo 无证书摘要或签名字段，trace 可能泄露连接秘密。禁明文回退，禁秘密日志，限制长度/编码/版本，一次性会话销毁。协议公开实现未见可证明对端公钥真实性的路径。
- transfer/receiver_client.rs：WS 与 HTTP 均接受无效证书，未建立同一经认证会话；transfer/protocol.rs 的 SendRequest 无来源认证文件清单/哈希。接收器整体 ZIP 和成员读入内存、直接按文件名覆盖，未加大小/文件数/膨胀率限制。TLS 必须使用独立可信来源认证的证书或已验证应用层认证；禁首次观测自动信任。需绑定真实可信身份、明确会话/请求及安全下载端点、限制响应重定向与代理，校验完整性，使用有界流式隔离、原子无覆盖提交。
- CatShare app/src/main/java/moe/reimu/catshare/models/P2pInfo.kt 同样无证书指纹字段；FakeTrustManager.kt 空的 checkServerTrusted/checkClientTrusted；services/P2pReceiverService.kt runReceive 使用该 trust manager、接受任意 hostname；services/P2pSenderService.kt 生成自签名 TLS 证书。此为公开参考实现缺少绑定的交叉佐证，并不证明实际荣耀原生协议没有可验证的另一路径。需要厂商公开文档、受信任的认证规范或经授权验证的凭据，才可继续安全验证。
- cattysend wifi/nm_dbus.rs 创建持久型 NetworkManager infrastructure 配置，主接口激活可能切断当前 Wi-Fi，自动 DHCP 无禁止默认路由设置；wifi/p2p_receiver.rs 记录连接在 IP 等待成功后，按 SSID 派生名字删除存在的配置，备用 nmcli 路径密码进 argv，失败清理非事务性。
- 解决要求：优先已存在的独立 P2P 设备/独立无线适配器，不能证明则 BLOCKED，主无线切换必须用户单独授权。资源建立前生成唯一 UUID，仅持内存临时连接，绑定专用接口和本地路由（不接管默认路由/DNS），确认内核及 NM 实际支持，后台清理只按自有对象路径/UUID，失败及退出收尾必须验证原网络未变；禁止杀死/重启现有服务或删除既有配置。NM 权限不足时阻塞，不提权绕过。
- daemon service.rs callback 自动同意，CLI 旧 JSON 行与 gRPC 不配套，--output 未传递；不能作为用户可用接收器。sender_server.rs HTTP 测试服务器和不同端口 WS 与 receiver HTTPS 同端点不匹配，不能称双向已实现。

## 不虚构认证：用户确认的边界
用户端点选择、一次性本地同意、临时热点绑定、BLE 写入地址和一次性请求 ID 只能缩小会话范围，不能替代可验证身份。单纯固定第一次见到的自签名证书只能保持连接一致性，不能证明荣耀原生设备身份。未获得真实独立认证证据时禁止开启文件接收；后续若能证明受信任的认证与完整性路径，需在组网前征得网络资源同意，并在具体发送请求（身份、文件数量、大小等）显示后再确认，只授权该会话，一次使用。无需账号的安全方案仍需真实验证。

## 离线 gate.rs
纯 Rust 安全门控示范，不接收/解析对端网络输入，不提供实际网络入口；只是负面测试与下一步接口契约。默认永远 BLOCKED。编译测试：
    rustc --test docs/ns-review/gate.rs -o /tmp/ns01-gate-tests
    /tmp/ns01-gate-tests
    rustc docs/ns-review/gate.rs -o /tmp/ns01-gate
    /tmp/ns01-gate
lbg Rust 1.92.0 实测 4/4；CLI 输出 NS01_RECEIVER_BLOCKED。未拨动蓝牙、Wi-Fi、未触碰日常系统。合成全部 evidence 的 ReadyForImplementation 不是实际放行也不是验收，仅证明状态机要求全部先决条件。
