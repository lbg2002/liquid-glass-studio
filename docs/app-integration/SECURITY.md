# 权限、隐私与故障安全

## 信任模型

信任已审核的扩展、管理器、由用户安装且校验过的本地组件及系统会话基础设施。网页、应用上报的数据、旧 D-Bus 活动、文件名、图标、通知正文、自报 appId、profile 名称与窗口提示均视为不可信。总线唯一名只表示某条连接。`GetConnectionCredentials` 可用于核对 Unix 用户与可得的进程属性。相同 UID、desktop 文件名、PID 或 argv 中的浏览器 origin 单独都不足以证明身份。

现有 GrantStore、私有文件和按 profile 配对能减少误用与跨连接冒用。对有能力以同一 Unix 用户读取密钥、篡改配置、控制客户端或执行任意代码的进程，不承诺强隔离。需要更强保证时依赖可核验的系统沙箱身份、可信代理或每次用户在受信端确认。身份无法核实时拒绝敏感能力。不可通过切换到旧 CLI、旧广播或 Shell Eval 绕过拒绝。

## 最小权限表

以下新增 scope 建立在现有授权存储规范上，使用独立命名空间和版本。**不扩充现有 MCP 默认授权。** display、interact、weather.read/refresh、config.read/write、view、hooks 继续遵守原语义。

| 能力 | 最小 scope | 附加条件 |
|---|---|---|
| 状态与通知 | activities.publish、notifications.show | 仅本来源和自己的 ID，两项分别控制。原通知策略仍有效 |
| 下载读取、关联、控制 | downloads.read、downloads.match、downloads.control | 分开授权。控制要求读权限及有效端口，match 仅短期本机路径匹配 |
| 主动分享页、回到该页 | page.share、page.return | 独立浏览器权限与手势，每次新导航失效。无 history 权限 |
| 显示私密字段 | sensitive.show | 按应用授权。锁屏和隐私策略仍优先 |
| 精确激活、恢复 | app.activate、window.restore | 绑定应用和当前窗口，真实点击。旧精确激活保留现有身份校验 |
| 本地文件定位、打开 | files.reveal、files.open | 限已登记引用和用户动作，打开不含执行 |
| 手动中转、自动中转 | transfer.add、transfer.auto | 后者额外要求前者、明确来源与根目录、可信完成事件。网页另需 page.share 和用户确认 |
| 日历 | calendar.read、calendar.write | 逐源，写操作即时确认和版本复核，后端权限优先 |
| 媒体与合作任务控制 | media.control、jobs.control | 仅已宣告动作。业务程序自己控制，不授予进程信号能力 |
| 管理状态 | bridge.inspect | 限已登记管理器，仅脱敏状态。无总线授权写方法 |

新增适配器和新增权限默认关闭。应用有效动作由授权、用户开关、运行条件和最新记录求交。对已存在的原生功能不追溯增加授权或悄悄扩大权限。用户关闭显示不等于同意后台采集，若无其他明确用途则停止采集。

## 配对与会话草案

1. 复用 `sdk/liquid_island/policy.py` 的安全文件处理和轮换思想，新增独立 `bridge-grants/v1` 存储。所有者通过管理器选择已知组件和范围，确认真实来源与权限。密钥只在本地两端可信组件中使用，按安装/配置隔离，禁止由未验证客户端按自报 ID 自动领钥。浏览器首次绑定需从已安装扩展发起，并在管理器核对短时配对码、扩展 ID 与渠道，不能只验证页面提供的字符串。
2. 管理器生成独立 32 字节随机 K 和随机 profileRef，保存路径在用户 XDG_CONFIG_HOME 下的 liquid-shell 私有目录。目录 0700、文件 0600、核对 UID、普通文件、拒绝链接和可写祖先风险，带锁原子替换。客户端只获得自身登记。浏览器扩展不持有桌面通用密钥。浏览器侧如需多配置区分，由已认证 Host 和扩展按配对凭据绑定，不能只信 profileRef。密钥、配对码与授权文件不进入导出或日志。
3. Shell 异步读取有限已启用授权文件，缓存只读记录和 generation，监控私有目录原子替换。默认拒绝未知、过期、旧版本或正在失效的授权。敏感操作前复查有效代次，连接断开即撤销。授权文件读失败时拒绝，不能沿用无限期旧缓存。
4. 客户端先解析唯一服务 owner 并将请求发往该唯一名，服务端从 invocation 获取客户端 sender。双方均核对总线身份，订阅 owner 变更期间的握手作废。nonce 各为 32 字节随机数的 64 个小写十六进制字符，challengeId 为 128 bit 随机值。使用经过验证的系统随机源和标准 HMAC-SHA256，不使用 Math.random 或自制散列。GJS 的安全随机源、[GLib HMAC](https://docs.gtk.org/glib/func.compute_hmac_for_data.html) 可用性及比较实现必须在目标版本验证，缺失时阻断外部通道。
5. 固定输入为 UTF-8 编码的 `LB1|role|clientOwner|serverOwner|adapterId|profileRef|grantGeneration|challengeId|clientNonce|serverNonce`。字段拒绝竖线、空值、控制字符及非规定字符。role 分别取 server、client。双方用 K 算 HMAC 并以固定长度、安全比较验证，5 s 内单用，错误后消耗挑战。requestId 去重不能延长有效期。双方要先通过共同测试向量再接入真实数据。
6. 服务端只在验证后按已存策略裁剪 requestedScopes。sessionId、epoch 和 taskRef 绑定唯一 sender、来源、profile、授权代次和任务。会话不可跨连接转移。选择更窄权限仍要拒绝未申请的动作。定向信号用唯一 destination，客户端校验实际发送者、对象、接口和当前 epoch。所有者消失或名称被替换时关端口，不带着旧授权连新 owner。
7. 撤销先在可信管理端使 generation 失效，立即通知 Shell 作废，Shell 清在途授权、资源、提示和动作并回执，再报告“已撤销”。离线时显示“已保存撤销，等待运行端确认”，新启动必须先读当前授权。已发出的业务动作不能假称撤回。重试前重新取得用户意图。安装不自动授权，过期、卸载和重置路径都要测试。

管理器首次身份由本地受信安装和私有登记建立。不得对外发布写授权、发钥或安装组件的通用总线方法。原有旧 API 可替换 well-known name，必须验证双向证明后再发敏感数据。若某客户端无法安全保存或证明身份，只支持原有限展示。

### LB-04 固定测试向量

下列值仅供隔离回归。K 为从 00 到 1f 顺序排列的 32 个原始字节。clientOwner 为 `:1.42`，serverOwner 为 `:1.7`，adapterId 为 `browser.chrome`，profileRef 为 `p01`。grantGeneration 和 challengeId 分别为 32 个小写 a、32 个小写 b。clientNonce 和 serverNonce 分别为 64 个小写 c、64 个小写 d。字段间使用一个 ASCII 竖线，末尾没有竖线和换行。输入中的 nonce 保留十六进制文本，只有 K 解码为原始字节。

| role | 预期 HMAC-SHA256 小写十六进制 |
|---|---|
| server | `2debcb227ebc20a1721a1ce8c844e110d4f36c74c7359dd2838e9070f4f49362` |
| client | `c48a49cf000788dde37f9873ce297663723465b08df75934e4f84c17391d5541` |

本次用 Python hmac 和 Node crypto 独立核算一致。实现时在 GJS、Host 和 SDK 重放，再分别替换一个 owner、一个 nonce 字符和 role，均不得通过原证明。该向量只验证编码和摘要，不验证整个认证流程。

## 输入和输出限制

- Native Messaging 要求用户清单绝对路径，Chromium 用精确 allowed_origins，Firefox 用明确 allowed_extensions。Host 根据实际浏览器参数再次核验，不接受消息体冒充 origin。仅 stdin/stdout，stdout 只允许协议帧。32 位本机字节序无符号长度，双向本项目上限 16384 字节，先验长度后分配。处理短读、粘包、EOF、写阻塞、异常退出和孤儿进程。禁用 HTTP、监听端口、调试端口和任意转发。
- D-Bus 字符串先限长度再验 UTF-8 字节，严控每轮工作。拒绝空帧、重复 JSON 键、超深结构（建议 6 层）、多余字段、类型混用、非有限数、过长数组、原型污染键和不可见控制符。原生 JSON.parse 无法单独检测重复键，需有界预检或选择能拒绝重复字段的解码实现。未经验证不开放外部能力。未认证 hello 每 sender 最多 2 次/10 s、全局 8 次/10 s，挑战总数≤8，过期移除。
- 快照建议按会话每秒最多 64 条、突发 32 条，全局每秒最多 128 条，受 [资源预算](POWER_BUDGET.md) 的批处理限制。另留有界终态与撤销通道，终态每个已登记任务只接受一次。触发限额时合并或拒绝，持续异常断开来源，不让恶意消息无限抢占主循环。
- 私有对象和可见投影分离。严禁把浏览器 snapshot、路径、标题、token、表单输入写入 legacy ListActivities、AlertReceived、运行配置、通知历史、崩溃日志或 CLI 参数。所有 toast、收起、展开、置顶、搜索、辅助功能文案和诊断走同一脱敏函数。隐藏内容不能仅靠 CSS。
- 对资源用途、文件类型、路径和时序执行 [资源交接规则](SYSTEM_INTEGRATION.md)。禁止任意 URL scheme、命令行、脚本、环境变量、PID、窗口标题和坐标。封面不能直接进入旧 CSS 的 url 字符串。日志默认关闭，开启后仅保留本地 128 条环形计数与原因码，最长 24 h，提供清除入口。关闭立即清空，禁止上传。

## 安全验收用例

| 用例 | 预期证据 |
|---|---|
| 两个独立总线连接声明相同 appId，旧连接断开后替换 owner | 不能覆盖/控制/清除对方任务，旧 sender 不再收到新动作 |
| 错扩展来源、伪造 hello、挑战复用、跨 profileRef、过期 generation、服务名换主 | 敏感数据发出前拒绝，无自动授权，无重连风暴 |
| 重复帧、乱序终态、旧按钮、双击取消、ACK 丢失 | 最多一个业务动作，明确反馈未知，不能重复执行 |
| 负值、越界、损坏 UTF-8、重复键、截断、深嵌套、超限、持续洪峰 | 内存受限，拒绝原因可查，其他适配器仍响应 |
| 撤销恰逢注册、等待、下载完成、文件交付或锁屏 | 旧结果丢弃。未经确认的动作、输出与敏感文本均不可用 |
| 文件更换、链接、非本地路径、损坏清单、组件被改 | 拒绝访问或覆盖，原文件与用户配置未变 |
| 合成敏感标记贯穿路径、标题、回复和网页 | 在第三方总线监听、旧列表、诊断、日志、导出和未授权界面均找不到测试标记 |

这些是拟新增能力的验收标准。旧 D-Bus 展示数据和同 UID 的历史风险单列，不得用新协议的验证结果替旧接口背书。
