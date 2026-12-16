# Ubuntu 原生联动与合作应用

## 一、通知、窗口与动画

### 点击决策

| 来源 | 一次点击允许执行的动作 | 必须停止的条件 |
|---|---|---|
| 原生通知 | 保留 NotificationProvider.activate / invokeAction 及原始深链接。先 observe，随后原动作一次 | 动作已失效、异常或超时即结束，禁止另发通知或再启动应用 |
| GTK Wayland 自有窗口 | 复用 AppActivation.begin 与定向激活，检查唯一 sender、真实 GTK app ID、窗口路径、Wayland 类型和本次时间戳 | 身份不可见、连接换主、窗口销毁、出现多个匹配或 focus 已被用户转移 |
| 轻笺 | 保留 BetterNotes 的 UUID、expand 和 pinplan-desktop 状态，role 必须为 expanded | 预览记录、标题、同一应用其他便签都不能授权 |
| 浏览器 / 编辑器内容 | 由可信来源通过已绑定的内容句柄自行恢复。仅被动观察应用最终焦点 | Host 不是浏览器 GTK 窗口所有者，不能拿 Host 的 sender 为浏览器窗口背书 |
| 播放器 | 先用同一 owner 的 CanRaise 和 Raise，精确身份已知时才加动画 | 不支持 Raise 且窗口不唯一，显示原生入口或隐藏“返回” |
| 明确“打开应用” | 只在点击、目标已验证且没有运行实例时使用 AppCatalog 的固定入口。已有窗口由应用自身激活 | “恢复指定内容”失败不能转为普通启动，不使用 _findMatchingWindow 的模糊首项 |

隐藏或最小化时先让应用自身显示绑定窗口，随后观察实际映射和可见性。新窗口必须属于本次请求，应用在恢复时改了窗口路径则放弃额外动画，不能把旧身份搬到另一窗口。原实现 `_checkDirect` 会跳过 is_hidden()，须专测最小化、跨工作区、已在前台和未映射。适配器不向外提供切工作区、改几何、置顶、焦点或执行命令的接口。

沿用当前单次 pending、2500/1800 ms 截止、不可交互 Clone。新的点击先取消旧观察。以舞台逻辑坐标计算起止，混合缩放不能重复乘像素倍率，起点取点击时岛的变换后矩形。目标矩形无效、显示器变更、源 actor 销毁、锁屏、概览或动画中途关停时销毁 clone、撤掉信号与 source。不要改真实窗口的尺寸、位置、透明度或置顶状态，不劫持 Mutter/Dock。system 和 none 都不添加岛过渡。电池时淡入≤140 ms，极省、系统关闭动画、减少动态效果时不加额外效果。

## 二、日历

### 共享服务只作被动观察

沿用 `WorkflowProvider._startCalendar`。会话名与接口 `org.gnome.Shell.CalendarServer`，路径 `/org/gnome/Shell/CalendarServer`。既有开关默认关。新增被动模式用不自动启动的名称观察，收到真实 owner 后再订阅并用名称代次保护。

| 输入 | 更新 |
|---|---|
| EventsAddedOrUpdated(a(ssxxa{sv})) | ID、标题、起止 Unix 秒与扩展字典。转换为毫秒。按与 Shell 同版本的 ID 规则先逐系列清一次，再批量插入所有实例，避免循环中互删 |
| EventsRemoved(as) | 对应实例或有边界的系列前缀删除，重新计算下一提醒，清已过期键 |
| ClientDisappeared(s) | 按完整 source UID 分隔符清理该来源，不影响相似前缀日历 |
| owner 消失 / 替换 | 旧快照失效，取消旧计时器。新代不借用旧来源标题、动作或授权 |

SetTimeRange 会影响 Shell 自身共享区间。新路径不可设置任意范围或 force_reload。只读取已暴露的范围元数据，缺失或错过初始批次显示“等待日历同步”或“仅已收到的日程”，不能显示“今天无日程”。日历原有五分钟提醒是回归项。若被动模式无法覆盖原先提醒，保留用户原有路径、停用新增日历增强，直到 EDS 替代路径过验。两条路径不能同时发提醒。现有主动刷新消耗独立报告，不能把它新增到默认路径。

### 需要完整视图时

1. 用户选源后才探测 ESourceRegistry、ECal、ICal 的实际 GI 版本及授权。先用测试日历验证服务激活、内存和网络。仅已运行且成本合格的服务允许持续异步本地视图。新增长期进程或远端请求超预算时退到用户打开时的单次快照，清楚注明时间。禁止再建常驻日历代理。
2. 仅为选中的来源创建有界区间视图，初始建议本地今天起至第 8 天零点，包含与窗口重叠的跨日事件。先接 objects-added、objects-modified、objects-removed、complete，再启动视图。按来源分别处理完整性、错误、删除和鉴权变化。避免 Shell 内同步 connect、展开和重排大批数据。GI 只有阻塞调用时移到短时进程，退出后不宣称实时。
3. 使用 EDS/ICal 展开规则和例外，处理 RRULE、EXDATE、RECURRENCE-ID、单次改期、取消与夏令时。规范键为 sourceUid + UID + 原实例 RECURRENCE-ID，非重复用固定空标识。记录修订号与修改时间，丢弃旧快照。全天按 DATE 和排他 DTEND，不能用 86400 秒推下一天。浮动时间按用户本地时区解释，避免二次转换。
4. 进行中采用 start≤now<end。下一项取未开始且未取消的最近实例。倒计时复用展示时钟，折叠时只排最近提醒、开始、结束或换日的单次截止。更改时区、系统时间、选源、休眠恢复和同步后重算。提醒键包括实例及原定提醒时刻，默认提前 5 分钟。全天单独展示，不发午夜会议。已有系统提醒且无法可靠识别重复时默认只显示日程，不再发一份通知。
5. 打开事件先验证已安装应用可接受的 UUID 映射与实例，失败退日期，再退日历应用。新建优先原应用编辑页。写入仅由管理器或用户确认的短时客户端在选定可写源执行，写前再查修订、时区、重复范围、受邀人及可能的同步副作用。冲突时停止，禁止隐式重试。完成仅适用于支持的 VTODO。普通 VEVENT 不提供“完成”。无额外云请求，用户确认写入后由既有日历后端按自身设置同步。

## 三、文件、菜单与中转站

### 可靠的进度来源

在 Nautilus 50.0 公共 XML 中没有找到可以旁观所有复制、移动的稳定进度接口。原应用继续自行执行，保留完成/失败通知。合作程序可报告自己的复制或移动，使用 `type=transfer` 和 bytes 或 items，ETA 未知就隐藏。只对用户在本应用主动发起的传输，才可接相应 Gio 异步进度回调。禁止为观察而重新发起操作、监控窗口、扫描整个文件系统或读取日志。

Nautilus 可选 MenuProvider 的 get_file_items 仅根据选择生成“加入灵动岛中转站”。点击后异步提交选中本地项，不枚举目录，不改原复制/移动菜单。其他管理器可用受支持的外部动作或拖放。优先复用 `app/drop_hub_reveal.py` 的 ShowItems(as,s) 和父目录回退。打开与定位是不同授权。

### 受限资源交接，拟议 feature `resource-v1`

- `resourceRef` 只标识发送者持有的资源。普通快照禁传路径。明确点击、已批准的单次菜单选择或预授权的安全下载完成才创建一次性 transfer / reveal / open 意图。每次绑定主体、任务、用途、nonce、允许根目录与到期时刻。权限不足不向应用索要路径。
- 在 `BridgeEvent` 的 action 中按用途索取引用。已协商 resource-v1 的 `ack` 可额外携带 `resources`，每项仅 `{ref,localUri}`，ref 必须命中当前意图，限制为本地 file URI，不允许 authority、查询、片段或非本地路径。多选菜单需事先由合作插件建立短时 session 并在桌面确认条数和用途，不允许后台任意应用推送路径。最多 30 项，仍受整帧 16 KiB 限制，超出分批并汇报逐项错误。该字段仅定向内存处理，不进状态表、日志或广播。
- 自动下载中转要求来源已配对、授权根已指定、任务明确 complete、危险检查通过、用户已开该应用自动加入、Hub 运行中。与桌面握手返回请求的动作绑定，不接受主动推送。自动路径仅允许已验证本地普通文件。符号链接、祖先目录替换、非本地挂载、可执行文件、脚本、.desktop、设备、管道、临时文件、无法确认的映射均拒绝。手动多选目录仅沿用现有受信用户选择路径。
- 可信执行端做异步验证并比对设备和 inode，实际使用前再验证。路径参考不保证文件永不变化。不能安全消除替换竞态时退为让用户在文件管理器确认。自动加入只保存引用，不打开、不执行、不启动 LAN。浏览器收尾阶段可交付已授权资源，短时引用只保留到展示期末，撤权即失效。
- 建议由 `DropHubCoordinator` 在启动托管进程时为可选协议建立专用私有双向管道或 socketpair，使用独立传入 FD、握手与代次，先在 GJS/Gio 中实验验证 FD 传递和非阻塞 I/O。保留 stdin 的单字节拖动协议。旧 Hub、独立启动的 NON_UNIQUE 实例或无独立通道时返回 unavailable，保留拖放，不能用名字猜进程。若需重启 Hub 才能加通道，在设置中明确提示并等待用户操作。
- Shell 到 Hub 的内部请求限定 `{v,batchId,items:[{ref,localUri}]}`，响应限定 `{batchId,results:[{ref,status}]}`。按 batchId + ref 去重，状态为 added、existing、overflow、missing、denied、failed。2 s 超时标未知，不静默重复提交。以 HubStore 实际保留结果对账，不能把 _on_drop_paths 的返回值当精确统计。默认 30 项，自动加入不得挤掉置顶或静默逐出其他项目，容量不足报告 overflow。继续使用唯一 HubStore、_record_drop、_rebuild_list，保留筛选、置顶、连续收集、拖出和原件。
- 自动加入后引用可能留在现有 Hub 状态中，开启前告知。撤销阻断今后转交，已主动保存的条目由用户管理。仅移除引用，不能删除原文件。

## 四、媒体与其他原生任务

在 `MprisProvider` 的现有订阅中补齐 root CanRaise、DesktopEntry 与 Player CanControl、CanPause、CanPlay、CanGoNext/Previous、CanSeek、Rate、xesam:album。能力未返回或失效按不可用，相关变更一次合并 GetAll。记录真实 owner，换主后丢弃旧序列。控件层与 dispatch 都检查 Can*，不能只禁用按钮。失去控制时仍显示媒体元数据。

曲目变更、Seeked、播放状态变化或展开才校正 Position。微秒转毫秒，在播放中以单调时间乘 Rate 外推，暂停冻结。SetPosition 要求有效 trackId 和当前曲目一致，支持相对 Seek 才降级，过期拖动丢弃。沿用 playing 优先级与用户选择，多个 busName 可切换。封面优先安全本地资源或应用图标，禁止在新路径把不可信 URI 拼进 CSS 或主动联网补图。Spotify、VLC、系统播放器及浏览器分别记录支持矩阵。

| 应用 | 首选输入与操作 | 缺失能力时 |
|---|---|---|
| 微信、QQ、Telegram、飞书、邮件 | 本机通知、原始动作、公开且授权的未读字段 | 只显示已收到的通知数，不能冒称应用未读总数。不复原被隐藏的正文 |
| 商店、更新 | 已运行且实际使用的 PackageKit 事务，验证系统总线 owner 与事务 Uid。按本机 introspection 核对接口名、事务列表变化、PropertiesChanged、Finished、ErrorCode。Percentage=101 为未知 | 默认只读。不创建事务获取进度，不代批系统权限。Snap、Flatpak 及不兼容后端保留通知 |
| 归档、压缩 | 自有任务进度或合作工具主动上报 | 只显示开始、完成和失败，不按文件增长猜比例 |
| VS Code | onDidSaveTextDocument、onDidStartTaskProcess、onDidEndTaskProcess，按执行实例绑定任务 | 保存事件不代表磁盘全局监视，缺失 exitCode 显示结果未知。不得上传工作区内容 |
| WPS、LibreOffice | 已核实的本地插件事件或 UNO 文档事件，报告保存与导出阶段 | 仅开始/结束时不造中间进度。WPS 缺 Linux 事件契约则以显式脚本或 SDK 为入口 |
| 终端、Git、GitHub 工具 | 用户选择的命令包装器或既有 shell-hook，进程自己的退出结果 | 不枚举其他终端，不监听所有命令或新增远端轮询。退出≠成功，按退出码区分 |
| Python、训练程序 | 程序内回调合并 epoch/step、总步数、速率、输出引用。仅程序声明的协作暂停点响应暂停 | 没有总数只报步数。不可对任意 PID 发信号。程序退出控制立即失效 |

## 五、本地智能体

保留 `liquid-agent`、`liquid-ctl`、AgentSession、标准与 Lite stdio、ask/result、卡片和运行监测。ZCode、Codex、DSH 按已授权本地会话主动触发。DSH 的真实 profile 适配未验证前仅给现有配置片段。禁止默认打开 hooks 或推断所有会话。每个用户选择、输入或审批绑定当前任务和代次。只有明确答复并匹配具体动作才进入上层流程。IntentOS 仍由原 Broker/Policy/账本校验和执行，卡片确认不能代替操作系统授权。

普通 MCP handle 对应现有活动。clear 仅移除展示，业务取消由合作方动作执行并回报。文件输出必须经过独立资源授权和可信本地应用引用，不能给模型开放任意本地路径读取、打开、执行或窗口选择。任务掉线、拒绝、过期或用户关闭卡片均不默认为批准。

### 合作 Broker 的单次用户意图（LB-20 候选）

`from liquid_island.approval import ApprovalIntent, ApprovalRelay`，使用已明确授权的 `intentos` profile 和 `interact` scope。Broker 自己生成 request_id、generation 和不可变请求摘要 SHA-256，并提供用户可读操作说明；不能用摘要代替具体说明。`relay.start(intent, ttl=60)` 只创建审批卡，现有事件循环按需 `relay.poll(current_intent, wait_seconds=0)`；可选择最多5秒的单次有界等待。无新线程/轮询服务。只有明确 `answered/action/approve` 才返回 approved，其他状态均不批准，结果只消费一次。关闭或异常释放句柄。示例 `sdk/examples/broker_approval.py`。执行前必须由原 Broker/Policy/账本重新验证同一请求、有效期、操作风险和原有 OS 权限；此接口不执行命令、不替代授权、不修改 IntentOS 仓库。示例及隔离 D-Bus fixture 不是实际 IntentOS 宿主验收。
