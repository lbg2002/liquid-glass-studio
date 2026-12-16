# Liquid Bridge 进度表

**2026-12-16：首轮实现进行中，新增路径仍默认关闭。** 审查以 [6af8e236](https://github.com/lbg2002/liquid-glass-studio/commit/6af8e236862a1bf3aeafbed508ea032487d67360) 和 [v3.2.2](https://github.com/lbg2002/liquid-glass-studio/releases/tag/v3.2.2) 为基线。以下审查证据针对原始基线；后续实现与 CI 在工作包记录中单列。正式标签及 Release 不变。

补充：[PR #3 候选自验记录](PR3-CANDIDATE-CHECKS-2026-12-16.md)（仅隔离测试，不纳入正式验收）。

## 审查证据

| 层级 | 状态 | 证据与局限 |
|---|---|---|
| 版本、代码和流程 | 已核对 | 146 个原 Git 文件逐一校验，基线 [Actions 49688686597](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49688686597) 成功。详见 [CURRENT_STATE](CURRENT_STATE.md) |
| 静态检查 | pass，仅原始快照 | Debian 13，47 个 JS/MJS 用 Node 语法检查，52 个 Python/入口用 AST 解析，JSON、XML、SVG 解析，Shell 脚本语法，严格 schema 编译 |
| 原有纯逻辑 | pass，非 GJS | Node 24.24.0，映射 print 到 console.log。island_logic、download_model、activation_logic、agent_protocol、agent_cards、weather_model、banner_guard 共 7 个原测试脚本 |
| 原有 Python | pass，限所列 | 系统 Python 3.13.5。test_app_bridge、test_liquid_ctl、test_agent_cli、test_agent_sdk、test_maintenance、test_local_integrations、test_agent_hooks、test_mcp_lite、test_hub_pins、test_pinplan_reader 共 10 个脚本。临时 HOME，memory GSettings。先前的自定义 CODEX_HOME 和镜像无执行位导致的错误，分别在隔离环境及还原 Git 模式后重跑通过 |
| 进程模型 | 已测有限样本 | [五轮微基准与复现脚本](POWER_BUDGET.md) 只比较合成标准输入输出负载，不是实际 Host 或桌面基线 |
| 本地 GJS / GTK | blocked | 当前执行环境缺 gjs、GTK4 GI 与真实桌面。test_nmc_locations 在 Gtk 4.0 加载时受阻。本地未完成全套总线 / Xvfb / MCP CI。基线远端结果另列 |
| 真实浏览器与桌面 | blocked | 当前环境的 Chromium 包装器找不到实际二进制，缺目标 Ubuntu、GNOME 50 Wayland、已配对浏览器、混合显示器与硬件功率计量。实际 Host、Snap/Flatpak、EDS、功耗、长稳、桌面升级回滚均待验证 |

## 工作包台账

优先从 LB-01 建立真机对照和 CI 检查入口。planned 表示尚未开始功能实现，blocked 针对已识别的执行条件，二者可并存。A 编号对应 [ACCEPTANCE](ACCEPTANCE.md)。详细依赖在 [BACKLOG](BACKLOG.md)。

| ID | 内容 | 状态 | 验收范围 | 实现提交 / 证据 |
|---|---|---|---|---|
| LB-01 | 基线与回归入口 | implemented / CI pass / desktop blocked | A01、A12 | [采集入口与证据](evidence/LB-01-2026-12-16.md) |
| LB-02 | 开关、偏好和授权隔离 | implemented (storage/config) / CI pass / desktop blocked | A01、A03、A11 | [证据](evidence/LB-02-2026-12-16.md) |
| LB-03 | 内嵌注册表与生命周期 | implemented (core skeleton) / CI pass / desktop blocked | A02 | [证据](evidence/LB-03-2026-12-16.md) |
| LB-04 | 身份、协议与定向通道 | partial (installed-chain CI pass; GNOME blocked) | A03、A10 | [证据](evidence/LB-04-2026-12-16.md) |
| LB-05 | 供电调度、任务状态和视图 | partial (opt-in local card projection and installed-chain CI pass) / desktop blocked | A02、A05、A12 | [证据](evidence/LB-05-2026-12-16.md) |
| LB-06 | 联动中心基础页面 | partial (component/pairing and visible-card opt-in CI pass) | A11 | [证据](evidence/LB-06-2026-12-16.md) |
| LB-07 | 精确激活与动画保护 | partial (per-app animation CI pass; real desktop blocked) | A04 | [证据](evidence/LB-07-2026-12-16.md) |
| LB-08 | 临时 Host 与组件配对 | partial (installed wrapper to monitored channel CI pass; real browser blocked) | A03、A06、A12 | [证据](evidence/LB-08-2026-12-16.md) |
| LB-09 | Chrome 与 Chromium 只读下载 | partial (MV3 paired token flow CI pass); real browser blocked | A05、A06 | [证据](evidence/LB-09-2026-12-16.md) |
| LB-10 | 下载来源仲裁与故障回退 | partial (match opt-in and installed-chain CI pass; GNOME blocked) | A05 | [证据](evidence/LB-10-2026-12-16.md) |
| LB-11 | 下载控制与已完成文件入口 | excluded by owner (2026-12-16) | 不纳入发布 | [范围变更](evidence/SCOPE-2026-12-16.md) |
| LB-12 | 受限中转与菜单 | excluded by owner (2026-12-16) | 保留原 Hub，不新增交接 | [范围变更](evidence/SCOPE-2026-12-16.md) |
| LB-13 | 包型兼容与其他浏览器 | partial (Edge/Firefox candidates and packaging CI pass; real browsers blocked) | A06 | [证据](evidence/LB-13-2026-12-16.md) |
| LB-14 | 主动网页分享 | partial (independent installed Host, popup and local card chain CI pass; real Chrome blocked) | A03、A06 | [证据](evidence/LB-14-2026-12-16.md) |
| LB-15 | 日历共享视图与提醒 | partial (shared signal/calendar model CI pass; real GNOME blocked) | A08 | [证据](evidence/LB-15-2026-12-16.md) |
| LB-16 | EDS 选源、编辑和日历打开 | partial (production observer isolated bus CI pass; EDS write blocked) | A08、A12 | [证据](evidence/LB-16-2026-12-16.md) |
| LB-17 | 媒体能力与多播放器 | partial (owner-bound media model CI pass; real desktop blocked) | A09 | [证据](evidence/LB-17-2026-12-16.md) |
| LB-18 | 桌面通知与系统任务 | partial (production observer isolated bus CI pass; real backend blocked) | A09 | [证据](evidence/LB-18-2026-12-16.md) |
| LB-19 | 通用任务 SDK 与研发集成 | partial (SDK and isolated D-Bus CI pass; real applications blocked) | A10 | [证据](evidence/LB-19-2026-12-16.md) |
| LB-20 | 本地智能体与自研应用 | partial (MCP isolation CI pass; broker intent relay and regression pending; real hosts blocked) | A04、A10 | [证据](evidence/LB-20-2026-12-16.md) |
| LB-21 | 联动中心完整管理 | partial (diagnostics and explicit integrity repair CI pass; true desktop blocked) | A11、A13 | [证据](evidence/LB-21-2026-12-16.md) |
| LB-22 | 综合验收与发布保护 | partial (release preflight CI pass; actual acceptance blocked) | A01–A13 | [证据](evidence/LB-22-2026-12-16.md) |

## 每包记录模板

复制下节补写。实现提交可由下一次证据提交回填 SHA，不自引用未生成的提交。每次变更保留原始失败和复测结果。可在 `docs/app-integration/evidence/` 按日期和工作包存脱敏报告，敏感材料不得入库。

### LB-XX · 日期 · 负责人

| 项目 | 填写内容 |
|---|---|
| 基线和候选 | 分支、完整 SHA、版本号、工作树是否干净、与前一验收的差异 |
| 依赖与范围 | 依赖提交、开启条件、用户可见改动、权限变更、兼容路径 |
| 环境 | 发行版、内核、GNOME/Mutter、Wayland、GPU、输出与缩放、应用版本/包型、供电和其他扩展 |
| 自动验证 | 测试编号、命令、输入、期望、实际、退出码、CI 链接 |
| 真机与安全 | 验证人、时间、复现步骤、每项结果、脱敏证据 |
| 性能 | A/B/C/D/E/F 组原始记录、CPU、PSS、进程、唤醒、网络、功率、P95、长稳低点、误差 |
| 限制 | fail / blocked / inconclusive、具体原因、影响能力、恢复条件与下一步 |
| 发布决定 | 关闭 / 实验 / 可发布范围、默认启用依据、回滚命令或入口、回滚实测 |

## 包型记录模板

| 浏览器与版本 | 渠道 / 包型 | Host / 扩展版本 | 握手 | 下载与控制 | 退出清理 | 权限撤销 | 证据与结论 |
|---|---|---|---|---|---|---|---|
| 待测 | DEB、Snap、Flatpak 分行 | — | planned | planned | planned | planned | 不宣告支持 |

## 收尾审查修复批次

| 批次 | 审查项 | 当前状态 | 证据 |
|---|---|---|---|
| F1 | R01/R02/R03/R08 | 候选实现；[累计 CI pass](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49773335081)、真实桌面 blocked | [F1](evidence/F1-2026-12-16.md) |
| F2a | R04/R16（排除范围） | 候选实现；累计 CI success，真实安装回滚 blocked | [F2a](evidence/F2a-2026-12-16.md) |
| F2b | R12/R13 | 候选实现；累计 CI success，真实包型验收 blocked | [F2b](evidence/F2b-2026-12-16.md) |
| F2c | R15/R16 证据校验 | 候选覆盖；R15/R16 主候选 CI success；跨进程复核待最终 CI；旧客户端/GNOME 竞态和实机回滚 blocked | [F2c](evidence/F2c-2026-12-16.md) |
| F3 | R05/R06/R07/R10/R11/R14 | 候选覆盖 6/6；主候选 CI success；复核待最终 CI；真实 EDS/宿主/多窗口 blocked | [F3](evidence/F3-2026-12-16.md) |
| F4 | R09/R17 | 候选覆盖 2/2；主候选 CI success；复核待最终 CI；真实 P95/功耗 blocked | [F4](evidence/F4-2026-12-16.md) |

## F1–F4 收尾汇总（候选覆盖，非正式验收）

全部 17 个审查项均有候选修复（F1 4/4、F2 5/5、F3 6/6、F4 2/2）；不等于每个风险已消除或 A01–A13 已通过。代码基线 `2e0176b407e0b083c2f102769705ac5022292893`，实际 CI 快照及剩余阻塞见 [FINALIZATION](evidence/FINALIZATION-2026-12-16.md)。LB-11/12 继续排除，新增联动继续默认关闭，正式 Release 不变。
