# 实现基线与差距

## 可复查的快照

2026-12-16 核对 [main 的基线提交](https://github.com/lbg2002/liquid-glass-studio/commit/6af8e236862a1bf3aeafbed508ea032487d67360)、[v3.2.2 Release](https://github.com/lbg2002/liquid-glass-studio/releases/tag/v3.2.2) 和 [Candidate checks 49688686597](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49688686597)。标签解析到同一提交，CI 为 success。发布附件为 `liquid-shell-3.2.2.tar.gz` 与 `SHA256SUMS`。扩展 [metadata.json](../../extension/metadata.json) 中整数版本为 26，显示版本为 3.2.2，目标 Shell 50。提交本指南后 main 自然领先这个标签。

按该 SHA 递归读取全部 146 个 Git blob，逐文件校验 Git 对象哈希。共 31,804 行，含扩展 42 文件、管理器 11、命令 4、SDK 14、测试 37、既有 docs 25，另有工作流、脚本、根目录、资源、预设与技能文件。代码做全树解析和交叉检索，关键链路按函数核对。以代码、当前测试和版本说明修正旧文档中的候选版字样。下列行号固定在上述提交，后续按函数定位。

## 入口地图

| 基线位置 | 已有行为 | 接入点及容易遗漏的约束 |
|---|---|---|
| [extension.js](../../extension/extension.js) 55–150、408–495、650 后 | enable 组装 PowerMonitor、IslandController、DropHubCoordinator、SurfaceBinder、BMS、WallpaperEngine。设置变化合并后重算并发布运行快照 | 沿用一次电源输入。新配置避免每个字节触发全局 apply。新增退出清理在旧依赖销毁前执行 |
| [powerMonitor.js](../../extension/core/powerMonitor.js)、[presets.js](../../extension/shared/presets.js) 121 后 | UPower、DisplayDevice 与 PowerProfiles 异步代理，解析 paused / eco-css / touch-only / adaptive | 默认 balanced 和初始 onBattery=false 并不能证明已插电。当前 Island 收到的是效果模式，需另传有来源的功耗上下文 |
| [islandController.js](../../extension/island/islandController.js) 84–132、267–365、407–516 | MPRIS 和通知走 _scheduleRender 的 idle，D-Bus、硬件、工作流直接 _recompute。私密处理主要作用于 notifList | 单纯给新模块加定时器仍可能被同步回调绕开。新数据入 extraList 前先投影，另查 toast、首选、统计和历史出口 |
| [islandLogic.js](../../extension/island/islandLogic.js) 410–532、609 后，[islandView.js](../../extension/island/islandView.js) 1006、1167、1392、1828、2731 后 | 合并 MPRIS 增强与通用卡，排序给 playing 和 priority≥85 额外权重。已有卡片协调、动作签名缓存和展开时 1 s 进度时钟 | D-Bus 清洗最多 4 动作，普通非媒体卡实际只画前 3。canControl 会切到媒体控制。保留 ID、置顶、输入焦点、拖动和旧演员缓存。外部不自定高优先级 |
| [workflowProvider.js](../../extension/island/providers/workflowProvider.js) 72–281，[downloadModel.js](../../extension/island/downloadModel.js) | XDG 下载目录和父目录监控，WATCH_MOVES、异步 NOFOLLOW 查询、每条目 pending 500 ms、临时后缀、重命名保 ID、完成保留 12 s | 文件模式显示观察写入量，250–10000 ms 样本差估算写入速度。移动进来的普通文件也可能显示完成。`dl:<原路径>` 只在本地，不能当浏览器 ID。必须在 _card 与 toast 之前仲裁 |
| 同一 WorkflowProvider 366–451 及 470 后 | 已有日历、GSConnect、截图和天气。日历用 AUTO_START、GetAll 与 SetTimeRange(...,true)，过滤过去的开始时间，提前 5 分钟发 12 s 提醒 | 不能再建第二套日历消费者。共享范围、全天语义、已开始日程、重复提醒和改期要单独处理。天气既有网络与重试纳入基线 |
| [providerScope.js](../../extension/island/providers/providerScope.js) | Cancellable、connect、subscribe、defer、同键单次 timer、异步 callBus 默认 NO_AUTO_START 和 4 s 超时 | timer 每次替换，连续事件直接调用会饿死刷新。销毁后异步返回仍需核对代次，动态重连要释放旧子作用域 |
| [mprisProvider.js](../../extension/island/providers/mprisProvider.js) 21–109、127–196、296–414 | ListNames、NameOwnerChanged、PropertiesChanged、Seeked、位置校正、SetPosition/Seek、Raise、网页来源补充 | 当前 canControl 固定 true、canSeek 初始 true，尚需 Can*、Rate、专辑、失效属性和 owner 切换保护。不可将一个总线名等同一个标签页 |
| [notificationProvider.js](../../extension/island/providers/notificationProvider.js) 481–521、[appActivation.js](../../extension/island/appActivation.js) 30–164 | 原通知/动作只调一次。被动观察 2500 ms，精确请求 1800 ms。GTK Wayland 核对 app、唯一 sender、窗口路径，轻笺额外核对 pinplan-desktop 的 (ssbb) 中 UUID 和 expanded | [activationLogic.js](../../extension/island/activationLogic.js) 已支持全局四样式、100–400 ms、按应用覆盖模式。普通 _raiseApp 仍可能用 _findMatchingWindow 的首个类名/后缀候选，新卡不得落入该路径 |
| [appCatalog.js](../../extension/island/appCatalog.js)、[islandToolsPanel.js](../../extension/island/islandToolsPanel.js)、[pinplan.py](../../extension/island/pinplan.py) | 应用目录图标、快速工具、轻笺只读预览与精确窗口唤起路径各自独立 | 目录用于展示。保留轻笺专用协议与 pinPlanActivation.js 兼容导出，不从预览推断窗口 |
| [dropHubCoordinator.js](../../extension/core/dropHubCoordinator.js) 70–228、[drop_hub.py](../../app/drop_hub.py) 572、639、1404 后 | 中转站原本就可能有一个托管 GTK 进程。--managed 使用 NON_UNIQUE，--drag-channel 的 stdin 只传拖动位 | 不能假定存在唯一 GApplication 名，不能往该管道写 JSON。独立可选通道方案见系统文档 |
| [drop_hub_logic.py](../../app/drop_hub_logic.py) 40、269、426，[drop_hub_dnd.py](../../app/drop_hub_dnd.py)、[drop_hub_reveal.py](../../app/drop_hub_reveal.py) | HubStore 默认 30 项、置顶与恢复、引用原件、批量拖放、ShowItems 失败打开父目录 | _on_drop_paths 对已有项也可能返回 1，不能作新增数。保留短名 10 字符簇、tooltip、横竖排、透明底、边缘入口和连续收集 |
| [dbusActivityProvider.js](../../extension/island/providers/dbusActivityProvider.js) 11–137、264–435、ListActivitiesAsync | Island 1.3。普通表以 appId 为键，带 activation 有跨 sender 保护，agent: 保留。旧活动可带 TTL，普通动作广播，DirectActivate 与回复有目标 | 非受保护旧卡不能承担授权。ListActivities 序列化记录，AlertReceived 会带正文。新私有数据不得复制进去。旧版可替换总线名也要求客户端验服务端 |
| [agentProtocol.js](../../extension/island/agentProtocol.js)、[agentCards.js](../../extension/island/agentCards.js)、[client.py](../../sdk/liquid_island/client.py) | 32 个托管活动、250 ms 服务端 update 限速、结果保留 120 s/128 条。SDK 每会话活跃 8、合计保留 32、写间隔 500 ms、TTL 上限 120 s | 继续使用令牌、generation、一次性互动、AgentWait、DirectTransport/CLI。旧 list 有活动内容，禁止代存敏感输入或授权材料 |
| [policy.py](../../sdk/liquid_island/policy.py)、[integrations.py](../../sdk/liquid_island/integrations.py)、[hooks.py](../../sdk/liquid_island/hooks.py)、[monitor.py](../../sdk/liquid_island/monitor.py) | 私有授权文件、轮换、标准与 Lite MCP、可逆集成和有限日志。DSH 配置为片段，旧自动 Hooks 已暂停 | SDK 检查无法替代入口鉴权。保留自动监听关闭，不能凭配置文件存在显示在线 |
| [main.py](../../app/main.py) 156、232–310、815、823–1001，[settings_bridge.py](../../app/settings_bridge.py) 170、494–581 | GTK4/Adw，导航按索引，920 px 切换，智能体与关于页惰性构建。概览/性能页存在 5 s 遥测 | 新增页要同时改导航和惰性分派。导入遍历 schema，扩展 SKIP_CONFIG_KEYS 同时影响 changed 监听。需分离导入限制与热更新 |
| [schema](../../extension/schemas/org.gnome.shell.extensions.liquid-glass-studio.gschema.xml)、[prefs.js](../../extension/prefs.js)、[liquid-ctl](../../bin/liquid-ctl) | downloads、mpris、dbus-api、drop-shelf 默认开，calendar 默认关。扩展首选项、管理器、CLI 有不同字段集 | 键全名见设置文档。两份 presets.json 和既有主题不得暗中打开联动。CLI 的 PRIVATE_KEYS 与 WRITABLE 分别审查 |

## 工程约束

[工作流](../../.github/workflows/ci.yml) 在 Ubuntu 24.04 跑严格 schema、Node 语法、GJS、Python、隔离总线、Xvfb、两种 MCP 和归档。`test_hub_pins.py`、`test_pinplan_reader.py` 与 `tests/regression/` 在该版没有逐项作为独立步骤运行。不能用扫描到测试文件代替运行结果。现有历史参考为 [桌面验收](../ISLAND-2.1-VALIDATION.md)、[本地集成](../LOCAL-INTEGRATION.md)、[交互卡片](../interactive-cards.md) 和 [历次状态](../tasks/local-agent/STATUS.md)。

**发布风险**　main push 且 test 成功后会执行 publish。读取 version-name，要求同名 RELEASE 文档，已有 Release 时退出，否则创建最新 Release。当前没有真机报告核验步骤。已有版本下文档提交不会替换 v3.2.2。新版本不可先升号再补验证。

[install.sh](../../install.sh) 使用用户目录软链接，[纯扩展包](../../scripts/pack-ego.sh) 只打包扩展相关目录。[维护逻辑](../../sdk/liquid_island/maintenance.py) 对受支持的干净 Git 工作树按稳定标签暂存、钉住前后提交、切换和回滚。[维护说明](../MAINTENANCE.md) 早段的“暂无正式版”已过时。不能把 Release 压缩包与 Git 更新渠道混为一谈，也不能把 SHA256SUMS 当作发布者签名。
