# Liquid Bridge 开发指南

适用范围为 Liquid Glass Studio / Liquid Shell，目标桌面为 Ubuntu 26.04 LTS、GNOME Shell 50、原生 Wayland。审查日为 2026-12-16，代码基线为 [v3.2.2 · 6af8e236](https://github.com/lbg2002/liquid-glass-studio/tree/6af8e236862a1bf3aeafbed508ea032487d67360)。本目录只交付设计和实施依据。**新增接口、配置键、组件、测试及预算均待实现或验证。** 当前进度以 [STATUS.md](STATUS.md) 为准。

## 先做什么

第一条可交付路径是 Chrome / Chromium 下载只读卡。用同一任务验证四件事。已知总量时显示可核对的百分比，未知时只显示已收字节。浏览器与目录同时有事件时，用户只看到一次开始和一次结束。关闭浏览器或撤销授权后立即移除控制。空闲时没有新增常驻进程和采样。

1. 从 [现状](CURRENT_STATE.md) 找到实际入口。按 [需求](REQUIREMENTS.md) 和 [可行性与一手资料](FEASIBILITY.md) 判断哪些能力可以承诺。
2. 先读 [资源预算与对照实验](POWER_BUDGET.md)、[信任边界](SECURITY.md)，再读 [架构](ARCHITECTURE.md)、[协议](CONTRACTS.md) 和 [适配器规范](ADAPTERS.md)。先测旧版并保存证据。
3. 按任务选读 [浏览器](BROWSER_BRIDGE.md)、[系统与应用](SYSTEM_INTEGRATION.md)、[设置界面](SETTINGS_UI.md)。已有 SDK 和 CLI 的可用示例在协议文档末尾。
4. 在 [工作包](BACKLOG.md) 里选依赖满足的最小项，按 [验收](ACCEPTANCE.md) 记录证据，更新 [状态表](STATUS.md)。同一包提交实现、回归和当时已知结果。远端 CI 结果随后补记，不能提前填通过。

## 审查后的取舍

| 问题 | 采用的方案 | 放弃或延后 |
|---|---|---|
| 空闲进程 | 现有控制器协调，原有 Provider 各自持有资源，浏览器活动期一条端口 | 通用 daemon、每应用一个后台、空闲心跳 |
| 下载 | 官方 API 提供字节与终态，速度按样本估算，目录保留作回退 | 从文件大小倒推百分比、断连后假装按钮有效 |
| 文件管理器 | 复用 ShowItems，菜单提交选中项，合作方主动上报进度 | 全量捕捉 Nautilus 内部复制进度 |
| 日程 | 被动消费共享范围，完整日程单独验证 EDS | 周期强制刷新 GNOME 共享范围 |
| 定位与操作 | 保留原生通知动作、轻笺和精确激活，失去身份就撤掉控制 | 根据标题猜窗口、跨程序任意控制 |
| 发布 | 新能力默认关闭，先在候选提交上做桌面验证 | 将 main 上的自动发布当作验收环境 |

## 交给实现模型

> 先读本目录 README、STATUS、CURRENT_STATE、POWER_BUDGET、SECURITY、CONTRACTS、BACKLOG、ACCEPTANCE 及目标包引用文档。核对当前 HEAD、版本、实际函数和用户改动。只做指定包或依赖满足的下一个包，首包 LB-01。不要重写已有 Provider、SDK 或更新器。先写失败用例，保持现有 CI 完整，新增回归接入 CI。每包独立提交并更新 STATUS，提供涉及文件、测试命令、实际结果、回退办法和证据路径。真机、沙箱包型或测量条件缺失时写 blocked，继续互不依赖的工作。不得以模拟替代桌面验收，不自动授权、启用、改版本或发版。协议与实测不一致时先更新证据和设计，再扩大能力。

一个 `blocked` 用例只阻止依赖该证据的能力通过或默认开启。允许继续做隔离测试、文档和无依赖实现。遇到 Shell 卡顿、错误聚焦、数据外泄或残留进程，先关闭新路径、恢复基线并保留脱敏证据。
