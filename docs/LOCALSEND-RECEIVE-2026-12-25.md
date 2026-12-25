# 跨端流转｜手机发现不稳定与连接被拒绝

2026-12-25 · 交给小特执行 · 诊断与开发计划，尚未修复

## 1. 先确认装的是哪一版

现场反馈为电脑能搜到荣耀手机，手机偶尔能看到电脑，选中 HTTP / Linux Desktop 后报 TCP Connection refused (os error 111)。本次失败发生在 TCP 建连，尚未进入 TLS、用户确认或文件写入。发送端显示 HTTPS 不能单独证明协议冲突。

| 检查对象 | 结果 |
| --- | --- |
| 本机安装入口 | GNOME 扩展软链接及 liquid-drop-hub 均指向同一工作树，元数据 v3.3.3，分离 HEAD [a1ae305](https://github.com/lbg2002/liquid-glass-studio/commit/a1ae305731a473aacc6fba0bd0df1bda1581263a)。该树无 transfer_service.py、transfer/ 或 libexec/，未见新版 transfer 配置。此入口只有发送和限时发现，没有持续收件能力。 |
| GitHub [main 审查基线](https://github.com/lbg2002/liquid-glass-studio/tree/10228421ad00c303a482bc01efb6e80a3dc8e86f) | 已有独立 Rust 接收服务。app/transfer_service.py:21–26、121–130、245 默认 eco 仅发送，off 关闭，仅 smart 智能待机在服务成功启动后持续接收。设置存在不等于服务健康。 |
| 证据边界 | 本次环境隔离了宿主网络、进程和会话总线，无法核对报错瞬间手机目标端口、实际监听 PID 或防火墙 REJECT。以下定位可信度高，仍需真机闭环。 |

项目自行实现 LocalSend v2 兼容协议。电脑主动发现对端只需要对端响应，不能据此判断本机可以收件。

### 最可能的故障链

1. 本机 app/drop_hub_flow.py:299 调用 discover，窗口 5.5 秒，可提前结束。app/localsend_client.py:461–496 启动随机端口 HTTP 临时服务，仅处理 POST /api/localsend/v2/register。
2. 同文件 526–572 对外发布 HTTP、Linux Desktop、随机端口，并在 finally 关闭。手机可能保留这条记录。窗口内请求 prepare-upload 得 404，窗口结束后再连该端口就可能被拒绝。与截图一致，尚未直接读取手机缓存。
3. 已在本机用 Python mock 运行原 discover，替换网络套接字、网卡列表和 HTTPServer，禁用邻居探测，注入测试端口 41001。5.508 秒后 server_close 被调用，公布的协议和型号吻合。直接调用处理器确认 prepare-upload 返回 404。41001 仅为模拟值，没有实测手机连接。
4. 主分支仍保留该路径，见 app/drop_hub_flow.py:285–292、app/localsend_client.py:457–579。Rust 在 transfer/src/receive.rs:456–495 发布 HTTPS / Linux / 53317。两者可能共用别名和证书指纹，手机可能更新为错误端点或显示重复设备。另有 probe_device 主动 POST register 固定上报 HTTPS 53317，临时服务启动失败也可能公布未就绪端口。单纯延长扫描或开放防火墙不能补上上传接口。

## 2. 实施顺序

### P0-A　先消除版本错位

- 从最新 main 独立工作树开发，保留当前安装目标用于回退。核对扩展、启动器、Python 模块、Rust 二进制和登录启动入口来自同一构建。检查发行包实际包含可执行的 libexec/liquid-transfer，避免用户首次接收时现场编译。升级保留设置、信任记录、证书与接收目录。
- 在测试机显式选择「智能待机 · 允许接收」，验证重新登录后无需打开中转站即可收件。保留 off、eco 的选择及首次安装默认值。禁止静默开启接收。旧版缺组件时明确提示升级，避免只写入 smart 就显示成功。

### P0-B　收件地址只由真实接收服务发布

- 删除 Python 临时 HTTP 注册服务器及其公告、回注路径。统一检查 discover、probe_device、_reply_register、发送请求 info 中的身份来源。区分发送方身份与可回连的接收地址，保留协议必需的发送方字段与证书校验。
- smart 下由 Rust 独占接收与发现响应。通过现有 D-Bus 增加有时限的发现请求及设备事件，复用同一个 UDP socket，处理 register 的对端信息并通知界面。只在 TLS、TCP、UDP 均就绪后公告真实 HTTPS 端点。按指纹去重，忽略自身，网络变更淘汰旧地址。关闭搜索只取消本次订阅。
- eco 下保留手动 IP、按需 GET /info 和被动发现，禁止通过 register 或组播虚报本机可接收。实测只支持注册回调的客户端，必要时提示切换智能待机。off 禁止扫描与传输。不要用随机端口、明文降级或额外常驻进程补救。
- 修复后让手机重新搜索，核对详情为 HTTPS / Linux，必要时移除旧 HTTP 条目。不能依赖清缓存修复重复公告。

### P0-C　让界面反映真实状态

- transfer/src/main.rs:264 起，listen 失败后仍 park。app/transfer_service.py:50–98 的 ensure 遇到已有服务会直接返回旧状态。将配置模式、进程在线、TCP 就绪、UDP 就绪、最近错误分别放入 Snapshot，避免比较中文字符串。失败后允许显式重试，按错误区分端口占用、无网卡、证书异常及缺少组件。
- transfer/src/receive.rs:483、497 的 while let Ok 遇错误会退出，外层可能仍显示正在监听。可恢复错误继续，持续失败更新状态、停止失效公告并有限退避重建。监听线程退出必须通知管理层。UDP 单独失效时保留可用 TCP 和现有传输，显示「可通过 IP 接收，自动发现不可用」。
- 设置页和中转站共用状态，平时只显示「仅发送 / 可接收 / 发现受限 / 接收不可用」，展开后提供端口、原因与重试。接收仍由灵动岛确认，保留按日归档、进度及打开文件和目录。

### P1　网络切换与低功耗

- 当前仅在默认接口入组，启动公告一次，回复共用 500 ms 限流。改为按允许的局域网接口加入组播并指定出站接口，按来源限速并设全局上限。处理 Wi-Fi 重连、地址变更、休眠恢复和 VPN 路由变化，合并事件后只重建受影响的成员关系，短暂补发公告。避免重复线程、重复订阅和持续扫网。
- 使用现有服务阻塞等待网络事件。空闲不新增守护进程，不在 GNOME Shell 主线程做连接、证书生成或文件 I/O。日志仅记录状态切换、接口、端口和错误类别，不记录密钥、令牌、文件内容或完整路径。

## 3. 真机取证与验收

在实际桌面会话执行下列只读检查。分别记录登录后、打开流转盘、关闭后 10 秒及 10 分钟、唤醒后的结果。对照手机所选 IP、协议和端口，确认端口持有者，排除原版 LocalSend 占用。不要输出完整配置文件。

```bash
readlink -f ~/.local/bin/liquid-drop-hub
readlink -f ~/.local/share/gnome-shell/extensions/liquid-glass-studio@lbg2002.github.io
ss -lntup | grep -E '53317|liquid-transfer|python|localsend'
gdbus call --session --dest io.github.lbg2002.LiquidTransfer \
  --object-path /io/github/lbg2002/LiquidTransfer \
  --method io.github.lbg2002.LiquidTransfer.Snapshot
```

若手机访问正确地址仍被拒，先查绑定地址、监听归属和局域网拒绝规则。若手动 IP 可用而自动发现失败，再查 UDP 53317、224.0.0.167 入组、无线客户端隔离和多网卡路由。不要默认关闭防火墙或全网开放端口。

| 验收场景 | 通过条件 |
| --- | --- |
| 本机旧版与新版对照 | 先留存旧版模拟回归，再验证新版扫描过程中及结束后均无临时 HTTP 接收公告，启动失败也不虚报 |
| off / eco / smart 切换 | off 无活动，eco 能发且不冒充接收端，smart 登录即就绪；反复切换无残留监听，传输中阻止破坏性切换 |
| 荣耀手机双向互传 | 先不打开电脑流转盘，再反复打开关闭；立即、10 秒、10 分钟后均可从手机发起确认。连续 10 轮记录发现耗时、成功次数与失败阶段，电脑反向发送仍正常 |
| 断网、重连、睡眠、多网卡 | 无需重开面板恢复发现，旧地址不再发布，已有任务有明确结果 |
| 占用端口、组件缺失、线程故障 | 显示具体原因，无假在线；解除占用后可恢复，无重复实例 |
| 文件与功耗 | 单文件、多文件、拒绝、取消、同名保护、内容校验通过；比较 10 分钟空闲 CPU、唤醒、网络包和进程数，禁止周期性全网探测 |

小特按 P0-A、P0-B、P0-C、P1 分批提交，补齐 Python 与 Rust 自动回归、打包安装测试及真机记录。报告写明提交、安装路径、模式、手机端版本和实测结果。未完成真机互传的项目标记待验证，不以单测代替验收。
