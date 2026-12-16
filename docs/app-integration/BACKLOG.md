# 可独立开发和验收的工作包

本表所有路径相对仓库根。为缩短表格，裸文件 `islandController.js`、`islandView.js`、`islandLogic.js`、`appActivation.js`、`activationLogic.js`、`activationPrefs.js`、`downloadModel.js` 以及 `providers/`、`bridge/` 均在 `extension/island/`。文内 bridge 目录、integrations 目录及 `test_lb_*` 为新建建议。先核对当前代码再创建，若上游已有实现则适配它。

## 范围变更（2026-12-16，用户明确要求）

LB-11、LB-12 排除本轮及后续默认开发：不增加下载暂停/继续/取消、完成文件入口或下载文件与中转站交接。原浏览器和 Hub 功能保留。LB-14 中依赖 LB-12 的中转子项同时排除；其余独立工作包继续，未验收不得视作通过。

## 执行规则

- 各包是最小可独立撤回的提交单元。含多个渠道或读写子项时可再拆同编号后缀提交，禁止把关键验收移到无法追踪的后续承诺。每次附相关单元和集成回归、[STATUS](STATUS.md) 和证据。同一包的测试加入 [.github/workflows/ci.yml](../../.github/workflows/ci.yml)，保留旧命令和失败阈值。
- 依赖表示开发所需契约已具备。相关真机证据缺失时允许在关闭的实验路径继续隔离开发，不能发布或默认启用该能力。LB-22 对未纳入本次发布的 P2/P3 可记明确排除、保持关闭并保留状态，不允许把失败改写为通过。
- 执行入口为 [协议](CONTRACTS.md)、[安全](SECURITY.md)、[功耗](POWER_BUDGET.md) 和 [验收编号](ACCEPTANCE.md)。每包共同完成条件为基线 CI 未退化、定向测试实际运行、关闭路径可回退，无真实环境则保留 blocked。所有数值均是目标。
- 首条可演示路径按 LB-01 → 02 → 03 → 04 与 05 → 06 → 08 → 09 → 10。LB-07 可在媒体与下载控制前单独完成。日历、研发和媒体无需等待 Firefox。首轮演示只读，不承诺已交付按钮。

| 包 | 交付单元 | 直接依赖 | 验收 |
|---|---|---|---|
| LB-01 | 基线与回归入口 | 无 | A01、A12 |
| LB-02 | 开关、偏好和授权隔离 | LB-01 | A01、A03、A11 |
| LB-03 | 内嵌注册表与生命周期 | LB-02 | A02 |
| LB-04 | 身份、协议与定向通道 | LB-03 | A03、A10 |
| LB-05 | 供电调度、任务状态和视图 | LB-03 | A02、A05、A12 |
| LB-06 | 联动中心基础页面 | LB-04、LB-05 | A11 |
| LB-07 | 精确激活与动画保护 | LB-03、LB-05 | A04 |
| LB-08 | 临时 Host 与组件配对 | LB-04、LB-06 | A03、A06、A12 |
| LB-09 | Chrome 与 Chromium 只读下载 | LB-08、LB-05 | A05、A06 |
| LB-10 | 下载来源仲裁与故障回退 | LB-09 | A05 |
| LB-11 | 下载控制与已完成文件入口 | LB-07、LB-10 | A03、A06 |
| LB-12 | 受限中转与菜单 | LB-11 | A07 |
| LB-13 | 包型兼容与其他浏览器 | LB-08、LB-10 | A06 |
| LB-14 | 主动网页分享 | LB-08、LB-07 | A03、A06 |
| LB-15 | 日历共享视图与提醒 | LB-03、LB-05 | A08 |
| LB-16 | EDS 选源、编辑和日历打开 | LB-15、LB-06、LB-07 | A08、A12 |
| LB-17 | 媒体能力与多播放器 | LB-05、LB-07 | A09 |
| LB-18 | 桌面通知与系统任务 | LB-05、LB-07 | A09 |
| LB-19 | 通用任务 SDK 与研发集成 | LB-04、LB-05、LB-07 | A10 |
| LB-20 | 本地智能体与自研应用 | LB-19、LB-07 | A04、A10 |
| LB-21 | 联动中心完整管理 | LB-06、LB-07、LB-08 | A11、A13 |
| LB-22 | 综合验收与发布保护 | 本次发布范围内的 LB-01–21 | A01–A13 |

## LB-01　基线与回归入口

本包没有前置依赖。

| 项目 | 实施要求 |
|---|---|
| 入口 | `tests/regression/`、`tests/bench_local_transport.py`、`tests/bench_mcp_resources.py`、`.github/workflows/ci.yml` |
| 实现步骤与接口 | 固定 6af8e236 和候选 SHA，记录环境、进程树、source、Actor 与匿名计数。补采集脚本和报告模板。把 test_hub_pins.py、test_pinplan_reader.py 接入现有 CI，按退出码判断。 |
| 权限边界 | 采集器只在测试启动，不采标题、文件名或命令行。 |
| 资源上限 | 运行时新增 0。测量器开销单列。 |
| 单元测试 | tests/test_lb_metrics.py 验证 CPU 单位、PID 复用、PSS 汇总及缺值。 |
| 集成与完成标准 | A01、A12。旧 CI 原样通过，有 A 组记录或明确 blocked 的字段、命令与环境。 |
| 回退 | 保留证据，移除采集器入口，旧检查不变。 |

## LB-02　开关、偏好和授权隔离

依赖 LB-01。

| 项目 | 实施要求 |
|---|---|
| 入口 | `extension/schemas/*.gschema.xml`、`extension/extension.js`、`app/settings_bridge.py`、`bin/liquid-ctl`、`sdk/liquid_island/policy.py` |
| 实现步骤与接口 | 按设置表加默认关闭键。把导入排除与 changed 排除分开。建立独立授权命名空间，私有文件原子写入、轮换和复核。 |
| 权限边界 | 旧主题、配置导入、MCP 和未配对客户端均不能启用或扩大权限。 |
| 资源上限 | 关闭仅一次布尔读取，无新增后台和授权轮询。 |
| 单元测试 | tests/test_lb_settings.py 覆盖旧 schema、损坏配置、撤权、文件权限、导入及重置。 |
| 集成与完成标准 | A01、A03、A11。在 memory backend 交叉验证 GUI/扩展/CLI，旧配置升级不改变原功能。 |
| 回退 | 先撤销新授权，再关闭开关。旧版忽略新增键。 |

## LB-03　内嵌注册表与生命周期

依赖 LB-02。

| 项目 | 实施要求 |
|---|---|
| 入口 | `extension/extension.js`、`islandController.js`、`providers/providerScope.js`、`新 bridge/core.js`、`registry.js` |
| 实现步骤与接口 | 注入已有 Provider 引用，按需导入内建工厂。实现 start/configure/stop/destroy 和子 scope。处理登录、锁屏、休眠、owner 更替和迟到回调。 |
| 权限边界 | 只加载内置工厂。异常局部清理，不改变旧 Provider 生命周期。 |
| 资源上限 | 关闭零实例，空闲无周期 source。故障至多 3 次有界重连。 |
| 单元测试 | tests/test_lb_lifecycle.js 注入导入失败、双 destroy、延迟完成与反复 configure。 |
| 集成与完成标准 | A02。隔离总线换主，100 次启停后新增资源为零，坏适配器不影响天气和通知。 |
| 回退 | 卸载新 Core，保留原 configure/start。 |

## LB-04　身份、协议与定向通道

依赖 LB-03。

| 项目 | 实施要求 |
|---|---|
| 入口 | `providers/dbusActivityProvider.js`、`bridge/protocol.js`、`sessions.js`、`sdk/liquid_island/policy.py`、`新 tests/lb_bus_fixture.js` |
| 实现步骤与接口 | 在原 XML 增加能力及异步 BridgeRequest、GetBridgeStatus、定向 BridgeEvent。先做配对证明跨语言测试向量，再做 sender 绑定、epoch、配额、状态和撤销。 |
| 权限边界 | 旧列表与广播不出现新记录。双向证明、唯一 owner、不可跨会话复用。 |
| 资源上限 | 单帧≤16 KiB，最多 8 会话、8 个同时挑战，无空闲租约心跳。 |
| 单元测试 | tests/test_lb_protocol.js 验证字段、重放、重复键、挑战超时和 ACK 幂等。 |
| 集成与完成标准 | A03、A10。tests/test_lb_bus.py 用两个独立连接和假服务更替，实证定向隔离。旧客户端兼容。 |
| 回退 | 关闭新增 capability 和方法处理，旧接口保持。 |

## LB-05　供电调度、任务状态和视图

依赖 LB-03。

| 项目 | 实施要求 |
|---|---|
| 入口 | `extension/core/powerMonitor.js`、`extension/shared/presets.js`、`islandController.js`、`islandLogic.js`、`islandView.js`、`新 bridge/store.js`、`scheduler.js`、`projection.js` |
| 实现步骤与接口 | 传入电源有效性。实现单调时钟、按键覆盖及有界批处理。在 extraList、toast、置顶、统计前统一投影，动作签名复用。 |
| 权限边界 | 无原始 URI、令牌或标题进入未授权界面。外部优先级不能抢占审批。 |
| 资源上限 | 按 500/1000/2000/5000 ms 档，64 活动上限，空闲无 source。 |
| 单元测试 | tests/test_lb_scheduler.js 用假时钟覆盖 1000 Hz、跨档、终态抢先、隐藏和过期。 |
| 集成与完成标准 | A02、A05、A12。受控视图计数与 GNOME 帧追踪均无全卡逐帧重建。 |
| 回退 | 移除新快照合并，走旧渲染。 |

## LB-06　联动中心基础页面

依赖 LB-04、LB-05。

| 项目 | 实施要求 |
|---|---|
| 入口 | `app/main.py`、`app/settings_bridge.py`、`新 app/integration_center.py`、`app/agent_center.py（参考）` |
| 实现步骤与接口 | 统一导航、懒加载、总开关、应用列表与原因码。对接 status 与 statusChanged，区分 installed、authorized、ready、active。 |
| 权限边界 | 管理器会话仅 inspect，普通状态不展示来源详情。 |
| 资源上限 | 每次进入一次快照，切出零新增刷新。 |
| 单元测试 | tests/test_lb_center.py 覆盖未知字段、无 owner、过期测试、禁用和导航索引。 |
| 集成与完成标准 | A11。Xvfb 实测宽窄模式、快速切换与失联恢复，UI 不显示虚假在线。 |
| 回退 | 移除新增页面入口，旧通知、模块和关于页可达。 |

## LB-07　精确激活与动画保护

依赖 LB-03、LB-05。

| 项目 | 实施要求 |
|---|---|
| 入口 | `islandController.js`、`appActivation.js`、`activationLogic.js`、`providers/notificationProvider.js`、`app/activation_settings.py`、`activationPrefs.js` |
| 实现步骤与接口 | 在旧兜底前路由绑定动作。保留 PinPlan 和 notification 原动作。加入按应用样式、时长覆盖。补最小化、隐藏、混合坐标和取消路径。 |
| 权限边界 | 不以窗口标题、WM_CLASS 后缀或 PID 授权，失败不二次启动。 |
| 资源上限 | 单次 pending、单 Clone，1800/2500 ms 截止，省电简化。 |
| 单元测试 | 扩展 tests/test_activation_logic.js 与 tests/test_activation_settings.py，覆盖系统禁动画及优先级。 |
| 集成与完成标准 | A04。tests/test_activation_dbus.py 及双屏实机验证每次仅一个原动作，零误激活。 |
| 回退 | 忽略新增规则，恢复原动画与原生通知处理。 |

## LB-08　临时 Host 与组件配对

依赖 LB-04、LB-06。

| 项目 | 实施要求 |
|---|---|
| 入口 | `新 integrations/native-host/`、`app/browser_components.py`、`app/integration_center.py`、`sdk/liquid_island/integrations.py（参考）` |
| 实现步骤与接口 | 做单次 ping、长度帧解码、固定来源校验与 D-Bus 会话映射。先提供用户级清单预览、安装和撤回，再做端口复用与退出。 |
| 权限边界 | 不开放网络，不转发任意方法。核对真实扩展 ID、渠道、配对文件、绝对路径和安装摘要。 |
| 资源上限 | 无任务零 Host。收尾≤2 s，必须测单发/复用。 |
| 单元测试 | tests/test_lb_host.py 覆盖分片、粘包、超限、EOF、慢读、错来源及文件冲突。 |
| 集成与完成标准 | A03、A06、A12。隔离总线完成握手与关闭，浏览器发起实际测试，清单可无损移除。 |
| 回退 | 停用来源并按摘要移除自有清单，禁用扩展。 |

## LB-09　Chrome 与 Chromium 只读下载

依赖 LB-08、LB-05。

| 项目 | 实施要求 |
|---|---|
| 入口 | `新 integrations/browser/chromium/`、`integrations/browser/shared/`、`bridge/downloads.js`、`downloadModel.js` |
| 实现步骤与接口 | 同步注册 MV3 事件。按活跃 ID 查询并规范化，处理并发、未知总量、危险状态、暂停、恢复和秒完成。先走影子输出，LB-10 前不在生产 UI 发布。 |
| 权限边界 | 最小权限，不转发原始 DownloadItem，排除隐身和敏感 URL。 |
| 资源上限 | 单个活动端口/配置，一轮一个在途批次，暂停停止采样。 |
| 单元测试 | tests/test_lb_browser.mjs 回放已知/未知值、回退、压缩大小、隐身、丢事件与 worker 重建。 |
| 集成与完成标准 | A05、A06。Chrome 与 Chromium 分开记录实际样本，与下载面板核对，未知时无进度条。 |
| 回退 | 断开扩展，保留目录监控。 |

## LB-10　下载来源仲裁与故障回退

依赖 LB-09。

| 项目 | 实施要求 |
|---|---|
| 入口 | `providers/workflowProvider.js::_watchFiles`、`bridge/downloads.js`、`islandController.js::_onProviderToast`、`islandView.js` |
| 实现步骤与接口 | 把文件观察与输出分开。建立 viewId、matchTag、rename 链、终态表。先决定展示源再发卡或 toast。测试通过后才开放实验开关。 |
| 权限边界 | 关联仅用于展示。不可按同名文件或时间接管控制，不扩大目录范围。 |
| 资源上限 | 原 500 ms 合并，弱提示等待≤1 s，128 墓碑/120 s。 |
| 单元测试 | tests/test_lb_fusion.js 覆盖双向到达次序、冲突、迟到 rename、断开、重连、拒绝匹配。 |
| 集成与完成标准 | A05。临时目录真实 Gio 事件加浏览器双源验证单卡单终态，未关联文件不丢失。 |
| 回退 | 去掉仲裁出口，恢复原 _card 与 toast。 |

## LB-11　下载控制与已完成文件入口

依赖 LB-07、LB-10。

| 项目 | 实施要求 |
|---|---|
| 入口 | `bridge/actions.js`、`bridge/sessions.js`、`integrations/browser/shared/`、`integrations/native-host/`、`islandController.js` |
| 实现步骤与接口 | 按 taskRef 定向请求，二次核验源端任务与权限。实现 pause/resume/cancel/show、受限 resource-v1 和下载列表降级。 |
| 权限边界 | 取消确认。禁止 acceptDanger、删除文件、任意地址导航及模拟用户手势。 |
| 资源上限 | 每任务一个在途动作，超时 3 s 不重发。暂停宽限≤15 s。 |
| 单元测试 | tests/test_lb_download_actions.mjs 断言双击、替换 ID、ACK 丢失和撤权竞态。 |
| 集成与完成标准 | A03、A06。真实控制一次，浏览器状态回证，端口断开即撤按钮，危险文件无打开。 |
| 回退 | 关闭 downloads.control 和文件授权，保留只读。 |

## LB-12　受限中转与菜单

依赖 LB-11。

| 项目 | 实施要求 |
|---|---|
| 入口 | `extension/core/dropHubCoordinator.js`、`app/drop_hub.py`、`app/drop_hub_logic.py`、`app/drop_hub_reveal.py`、`新 integrations/nautilus/` |
| 实现步骤与接口 | 验证独立 FD 与双向 ACK，保留原拖动位。实现手动与已授权自动加入、选中多项的菜单、逐项结果和重复请求去重。 |
| 权限边界 | 仅允许真实选中或可信完成的资源。拒绝链接替换、非本地 URI 和未授权目录，不动原件。 |
| 资源上限 | 不额外启动 Hub，单批≤30 且≤16 KiB，ACK 2 s 超时。 |
| 单元测试 | tests/test_lb_transfer.py 验证容量、重复、置顶、链接、部分失败和引用恢复。 |
| 集成与完成标准 | A07。Xvfb、托管进程和实机 Wayland 拖入拖出、连续收集、混合屏幕均保留。 |
| 回退 | 关闭独立通道，卸载本项目菜单，恢复纯拖放。 |

## LB-13　包型兼容与其他浏览器

依赖 LB-08、LB-10。

| 项目 | 实施要求 |
|---|---|
| 入口 | `integrations/browser/chromium/`、`新 integrations/browser/firefox/`、`app/browser_components.py`、`tests/regression/` |
| 实现步骤与接口 | 建立按渠道识别清单与实际 handler 的探测。Edge 与 Firefox 分别适配 ID、事件后台、启动参数、权限和 API 差异，逐项记录支持矩阵。 |
| 权限边界 | 不得关闭沙箱、开放调试、扩大 Flatpak 权限或伪造支持。 |
| 资源上限 | 缺组件无重试，空闲不新增代理，测试后关闭 Host。 |
| 单元测试 | tests/test_lb_packaging.py 使用隔离目录覆盖渠道别名、多个配置、缺失代理和清单篡改。 |
| 集成与完成标准 | A06。按每个包型记录安装、握手、授权撤销与回退，只有通过项可宣告支持。 |
| 回退 | 移除该渠道登记，回到原下载或通知。 |

## LB-14　主动网页分享

依赖 LB-08、LB-07。

| 项目 | 实施要求 |
|---|---|
| 入口 | `新 integrations/browser/share/`、`bridge/actions.js`、`app/integration_center.py` |
| 实现步骤与接口 | 单独清单与 activeTab 触发。实现临时标题、已有图标、短时返回和用户确认后的收藏。中转子项另依赖 LB-12。 |
| 权限边界 | 不读历史、正文、Cookie，不借用下载权限。导航、隐身或标签关闭撤销。 |
| 资源上限 | 短时分享≤15 s，零补图网络和永久端口。 |
| 单元测试 | tests/test_lb_page.mjs 覆盖标签重用、跨站、刷新、关闭、凭证链接和无下载权限。 |
| 集成与完成标准 | A03、A06。浏览器实际手势授权及失效后不再展示，不能打开错误页。 |
| 回退 | 停用网页组件，下载独立可用。 |

## LB-15　日历共享视图与提醒

依赖 LB-03、LB-05。

| 项目 | 实施要求 |
|---|---|
| 入口 | `providers/workflowProvider.js::_startCalendar`、`bridge/calendar.js`、`islandView.js` |
| 实现步骤与接口 | 单订阅共享信号，避免增强路径主动 SetTimeRange。构建范围完整性、变更、删除、提醒去重和进行中视图。 |
| 权限边界 | 仅选中来源。标题需授权。保留既有提醒，禁止同时启动两条消费链。 |
| 资源上限 | 一个最近截止，无轮询，无新增服务唤醒和网络。 |
| 单元测试 | tests/test_lb_calendar.js 覆盖系列批次、改期、删源、时间跳变与冷启动缺快照。 |
| 集成与完成标准 | A08。模拟服务及 GNOME 翻月比对，旧五分钟提醒无退化，否则增强路径保持关闭。 |
| 回退 | 只保留原日历路径。 |

## LB-16　EDS 选源、编辑和日历打开

依赖 LB-15、LB-06、LB-07。

| 项目 | 实施要求 |
|---|---|
| 入口 | `新 app/calendar_integration.py`、`bridge/calendar.js`、`app/integration_center.py` |
| 实现步骤与接口 | 用实际 GI 验证 ESourceRegistry、ClientView、异步实例和来源能力。补全天、重复例外和原生入口。在只读验证通过后单独提交可写子项。 |
| 权限边界 | 确认目标源、修订与范围，禁止静默写同步账户。只有 VTODO 支持完成语义。 |
| 资源上限 | 持续视图不能额外留常驻服务。选中来源有界，失败退按需快照。 |
| 单元测试 | tests/test_lb_eds.py 以本地 ICS 样例测夏令时、全天排他结束、异常实例与冲突。 |
| 集成与完成标准 | A08、A12。隔离本地测试日历写读回证，锁定权限、无依赖和共享范围变化可降级。 |
| 回退 | 撤销写入和来源，关闭视图，保留原生打开。 |

## LB-17　媒体能力与多播放器

依赖 LB-05、LB-07。

| 项目 | 实施要求 |
|---|---|
| 入口 | `providers/mprisProvider.js`、`islandLogic.js`、`islandView.js`、`islandController.js` |
| 实现步骤与接口 | 补 Can*、Rate、专辑、失效属性与 owner 保护。复用现有展开校准和播放优先级。精准标签辅助另依赖 LB-14。 |
| 权限边界 | 只控制对应 owner，未证实映射不切页。不新增外部封面下载。 |
| 资源上限 | 不增加 MPRIS 全局订阅和 Position 轮询，折叠停止动画时钟。 |
| 单元测试 | tests/test_lb_mpris.js 以假播放器验证空属性、换主、变速、Seeked、旧 trackId。 |
| 集成与完成标准 | A09。两个播放器与浏览器实测控制、暂停、切歌、焦点和停用后归零。 |
| 回退 | 恢复原媒体提供器，隐藏新入口。 |

## LB-18　桌面通知与系统任务

依赖 LB-05、LB-07。

| 项目 | 实施要求 |
|---|---|
| 入口 | `providers/notificationProvider.js`、`bridge/systemTasks.js`、`islandController.js`、`app/integration_center.py` |
| 实现步骤与接口 | 先按软件核实通知动作。只对实际存在且已批准的系统事务加只读订阅，处理错误、完成和未知百分比。 |
| 权限边界 | 仅当前用户任务，不读聊天记录，不主动启动服务、更新或安装。 |
| 资源上限 | 一份按需订阅，任务终止释放对象级监听。 |
| 单元测试 | tests/test_lb_system.js 覆盖 101、非本用户、未知客户端、动作消失与重复结束。 |
| 集成与完成标准 | A09。模拟事务加真实只读观察，原通知动作执行一次，未支持后端有明确降级。 |
| 回退 | 撤销事务适配，原通知独立。 |

## LB-19　通用任务 SDK 与研发集成

依赖 LB-04、LB-05、LB-07。

| 项目 | 实施要求 |
|---|---|
| 入口 | `sdk/liquid_island/client.py`、`新 sdk/liquid_island/bridge.py`、`sdk/examples/`、`bin/liquid-ctl`、`scripts/shell-hook.sh` |
| 实现步骤与接口 | 以现有校验和传输为基础提供会话式 start/update/end、协作动作和打开输出引用。给出 Python、GJS、CLI、VS Code 与文档插件示例。 |
| 权限边界 | 原 CLI 兼容，凭据不入 argv。控制只能回所属程序的显式回调。输出转交依赖 LB-12。 |
| 资源上限 | 同进程合并上报，禁止每个 batch 派生进程。任务结束即关闭。 |
| 单元测试 | tests/test_lb_sdk.py 测异常退出、取消点、错误终态、老 API、未知总步数和超时。 |
| 集成与完成标准 | A10。隔离总线跑双实验并发、编译失败、文档导出，不能互相控制。 |
| 回退 | 撤下新增命令与示例注册，旧 AgentSession 仍可用。 |

## LB-20　本地智能体与自研应用

依赖 LB-19、LB-07。

| 项目 | 实施要求 |
|---|---|
| 入口 | `sdk/liquid_island/mcp_server.py`、`mcp_lite.py`、`hooks.py`、`integrations.py`、`extension/island/agentProtocol.js`、`app/agent_center.py` |
| 实现步骤与接口 | 复用既有任务、ask/result、卡片和授权。测试 PinPlan、IntentOS、ZCode、Codex、DSH。业务取消和输出由已配对合作程序承接。 |
| 权限边界 | 审批只传意图，禁止自答、跨会话访问和默认开启 hooks。不给 MCP 直接路径或系统控制。 |
| 资源上限 | 保留 SDK 写间隔、活跃数、TTL。无额外智能体守护进程。 |
| 单元测试 | 扩展 tests/test_agent_sdk.py、test_agent_cards.js、test_agent_hooks.py 覆盖拒绝、关闭、过期和 stale。 |
| 集成与完成标准 | A04、A10。两种 stdio、真实宿主与轻笺逐项回证，未验证的 DSH 配置保持手动。 |
| 回退 | 撤销新增合作授权，原 MCP 和轻笺不改。 |

## LB-21　联动中心完整管理

依赖 LB-06、LB-07、LB-08。

| 项目 | 实施要求 |
|---|---|
| 入口 | `app/integration_center.py`、`app/browser_components.py`、`app/main.py`、`app/settings_bridge.py`、`extension/prefs.js` |
| 实现步骤与接口 | 完成分类、搜索、应用权限、来源、频率、动画、诊断、修复、卸载与重置。只为已交付适配器启用详情，逐包注册能力。 |
| 权限边界 | 安装、授权、连接三态分离，不覆盖手改文件和既有授权。 |
| 资源上限 | 离页零轮询，列表差量更新。组件操作不得阻塞 GTK。 |
| 单元测试 | tests/test_lb_center.py 增加权限冲突、无依赖、离页晚到、窄屏和清单冲突。 |
| 集成与完成标准 | A11、A13。Xvfb 及真实缩放验证无溢出、状态准确、修复可逆。 |
| 回退 | 保留基础页和已有管理入口，忽略高级偏好。 |

## LB-22　综合验收与发布保护

依赖 本次发布范围内的 LB-01–21。

| 项目 | 实施要求 |
|---|---|
| 入口 | `.github/workflows/ci.yml`、`install.sh`、`uninstall.sh`、`scripts/pack-ego.sh`、`sdk/liquid_island/maintenance.py`、`app/maintenance_page.py`、`extension/metadata.json` |
| 实现步骤与接口 | 归并各包证据并在升版前加入发布校验。按候选 SHA 验证安装、禁用、更新、回滚、包内容与旧组件组合。仅在正式发布任务中改版本和发布说明。 |
| 权限边界 | 不自动提权、联网安装、覆盖用户文件、自动重启桌面或替换旧 Release。 |
| 资源上限 | 完成全部资源矩阵与长稳实验，禁用归零，任何超预算需归因复测。 |
| 单元测试 | 扩展 tests/test_maintenance.py 和 tests/test_lb_packaging.py，覆盖错误版本、脏树、清单漂移和回滚。 |
| 集成与完成标准 | A01–A13。仅发布已验证范围。正式资产、标签、SHA256SUMS、升级与回滚证据齐全。 |
| 回退 | 发布前停止升版。已发布用固定旧提交回滚，必要时发更高修复版本，不挪旧标签。 |
