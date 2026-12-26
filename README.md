# Liquid Shell · 液态玻璃、灵动岛与华为风格文件中转站

面向 **Ubuntu 26.04+ / GNOME Shell 50（Wayland / X11）** 打造的低功耗 **iOS 27 清透液态玻璃（Liquid Glass）+ 灵动岛 2.0（Dynamic Island）+ 边缘吸附文件中转站（Drop Hub）** 桌面引擎与 GTK4/Libadwaita 可视化管理套件。

> **核心设计原则**
> - **默认清透冰晶（Zero Shimmer）**：默认风格采用克制通透的 frosted 冰晶玻璃质感与通栏贴顶玻璃栏，**默认关闭高调彩虹流光**，长时间使用看字不刺眼。
> - **触碰即渲 · 按需休眠（Touch-to-Render）**：不做后台全局指针轮询、不跑常驻 GPU 动画；鼠标离开交互区并完成回弹（默认 `260 ms`）后自动从场景树卸载 `Clutter.Effect` 着色器。
> - **事件驱动 · 按模块配置**：硬件、通知、下载、截图与工具箱全部基于 D-Bus / `GFileMonitor` 事件驱动，可在设置面板逐项开关。鲸游和进度等动态内容按需刷新。
> - **彻底无剪贴板监控**：不监听、不读取、不留存任何系统剪贴板历史，跨应用文件周转全部走原生 Wayland 拖拽协议。

---

## 软件更新

设置 → 软件更新 → 检查更新。发现新版时弹出本次变化、版本和下载大小，选择「立即更新」即可后台下载、校验并安装。选择「稍后」不会下载。仅主动检查正式版，安装前设置会自动退出，完成后收到桌面通知。若 GNOME 未加载新版，请注销后重新登录。

支持 Linux x86_64 的官方 Git 工作树和附带文件清单的新完整包。已有 3.4.1 及更早版本仍使用其原有升级入口，首次迁移请按原方式升级。源码压缩包没有预编译服务与清单。详见[更新说明](docs/SOFTWARE-UPDATE.md)。

## 3.4 交互更新

按 **Ctrl+F** 搜索设置。从「灵动岛外观 → 操作与动效」调整展开方式和时长，也可在中转站设置直接跳转。按 **Ctrl+A** 切换中转站当前筛选结果的全选状态。安装方式、跨设备服务构建和已知限制见 [3.4.0 发布说明](docs/RELEASE-3.4.0.md) 和 [体验与性能审查](docs/ISLAND-REVIEW-3.4.md)。

## 核心特性总览

### 1. 灵动岛 2.0（Dynamic Island）

- **固定宽度胶囊 + 时钟智能让位**
  - 胶囊**宽高固定**（默认宽度 `280 px`、高度 `30 px`、字号 `15 px`，均可在管理器自由调节），支持居中、偏左、偏右、靠左、靠右五档位置，并提供 `自动 / 始终 / 保持居中` 时钟避让模式。
  - **超长歌词 / 歌名自动横向平滑滚动（Marquee）**：长歌词不撑变形胶囊，同时支持悬停滚轮盲操切歌或调音量、隐私占用指示点（麦克风 / 摄像头 / 屏幕共享）与紧凑圆角数字未读角标。
- **统一卡片栈 + 原生弹出通知适配玻璃特效**
  - 点击胶囊原地平滑弹出统一规格的清透冰晶卡片栈（默认 `640×104 px`，基础字号 `18 px`，可在管理器调节宽高与字号），通知弹窗（`toast` 模式）同样挂载液态玻璃透镜高光并支持自定义停留时长（默认 `4 s`）自动收起。
  - 将光学透镜层（`lensLayer`）与卡片容器（`root`）分离：保留丝滑圆角投影，消除边缘直角阴影黑框。
  - 点击卡片图标或正文即可直接唤起/切换对应应用；媒体卡片支持上一首 / 播放暂停 / 下一首与进度条拖动跳转。
- **智能数据源与通知中心 2.0**
  - **通用 MPRIS 媒体适配 + 网页媒体识别**：自动识别本地音乐播放器及 B 站 / YouTube / 网易云 / QQ 音乐 / Spotify 等浏览器标签页。
  - **通知中心 2.0 增强**：验证码/取件码一键识别复制、同应用通知自动折叠聚合、15 分钟「稍后提醒」、内存级误关通知找回（不写盘）、全屏/会议自动静音免打扰、紧急关键词破冰置顶、按应用规则（置顶 / 屏蔽）与内联快捷回复。
  - **展开底部快捷微工具条**（收起零开销）：番茄钟专注、全能安全表达式计算器/单位换算、轻量 Markdown 便签、屏幕取色、防息屏（Caffeine）与护眼微光控制。

### 2. 华为风格边缘文件中转站（Drop Hub）

参考华为电脑「文件中转站（SuperHub）」交互设计，采用独立的边缘浮层（[app/drop_hub.py](app/drop_hub.py)）+ MIME 优先的 Wayland 异步拖拽引擎（[app/drop_hub_dnd.py](app/drop_hub_dnd.py)）：

- **常驻轻薄贴边，一眼可见**：
  - **空闲微透贴边长框**：列表为空且收起时，会在屏幕顶部（`148 × 13 px`）或左/右边缘（`13 × 124 px`）常驻一条近似透明的极简磨砂小边框与半透明抓手指示线——既不会找不到拖入入口，也不遮挡正文内容；拖动文件靠近或鼠标悬停/点击即可自动展开接收区。
  - **存有文件时展示计数角标**：暂存条目后胶囊保持清透常驻并显示当前暂存数角标，随时悬停或点击展开拖出。
  - **全屏同样常驻贴边**：无论普通窗口还是全屏场景，中转站均持续吸附于所设屏幕边缘；顶部吸附模式下，系统全屏自动隐藏 GNOME 顶栏时，中转站也会同步贴紧屏幕最顶端（`y = mon.y`）而不留空隙。
- **跨应用拖入 / 拖出（零复制不移动原文件）**
  - 绕开 GTK4 在 Wayland 下 `application/vnd.portal.filetransfer` 优先导致的门户超时阻塞问题，改用 `Gtk.DropTargetAsync` 按 `text/uri-list` → `x-special/gnome-copied-files` → `application/vnd.code.uri-list` / `codefiles` / `ResourceURLs`（VS Code / Electron / IDE）→ `text/x-moz-url`（浏览器）→ 图片字节 → `text/plain` / `UTF8_STRING` / `STRING` 的顺序异步读取。
  - 支持任意后缀本地文件（如 `.docx`、`.py`、`.log`、`.pdf`、压缩包等）、文件夹、网页/截图图片字节及文本片段；对于本地文件**仅记录真实路径**（元数据以 `0o600` 原子写入 `$XDG_RUNTIME_DIR/liquid-drop-hub/state.json`，不复制原文件也不占用家目录磁盘），拖入与拖出仅协商 `COPY` / `LINK`，**绝不触发 `MOVE` 误删源文件**。
  - 拖出时通过 `Gdk.ContentProvider.new_union` 同时提供 `Gdk.FileList`、`text/uri-list` 与 `x-special/gnome-copied-files`，支持单条拖出或勾选批量拖出到文件管理器、微信/QQ、浏览器与编辑器；内置一键安全打包 ZIP（严格 `O_NOFOLLOW` 防符号链接穿越）及可选按需局域网快传。

### 3. 桌面全域清透液态玻璃系统

- **6 套一键外观预设**（[shared/presets.json](shared/presets.json)）：
  | 预设 ID | 名称 | 特点 |
  | --- | --- | --- |
  | `ios27-clear` | **iOS 27 清透冰晶（默认）** | 零流光干扰 · 通栏贴顶静态玻璃（`0.38` 不透明度）· 下层窗口实时折射 |
  | `aurora-prism` | 极光双色流光 | 悬浮玻璃岛顶栏 · 触碰冰蓝紫罗兰扫光 |
  | `ubuntu-yaru-amber` | Ubuntu Yaru 暖琥珀 | 融合 Ubuntu 原生暖橙紫氛围与 Dock |
  | `frost-office` | 极简霜白雾面 | 加强柔雾与对比度 · 适合白底长文档办公 |
  | `cyber-night` | 深空黑曜清透 | 夜间通栏暗玻璃与柔和边缘高光 |
  | `ultra-eco` | 极致续航纯 CSS | 零 Shader 开销 · 仅保留轻盈半透明描边 |
- **顶栏自适应与无缝贴顶**：`static-glass` 模式下顶栏保持四周零缝隙贴顶并在窗口最大化/跨屏移动时加深底色；`floating-pill` 模式下呈现悬浮圆角胶囊并在最大化时自动贴边展开。
- **动态菜单、概览与弹窗折射**：所有顶栏菜单（包含 GNOME `apps-menu` 切换左侧分类时**动态重新生成**的右侧应用列表、Quick Settings 网格、子菜单）、日历通知中心、Dock Hover Preview、Overview 搜索框/文件夹与系统 OSD 均可实时挂载触碰液态玻璃。
- **电源感知自动降级**：通过 `UPower` 与 `PowerProfiles` D-Bus 自动监听交直流切换、低电量阈值（默认 `25%`）与系统省电模式，按策略降级至 `touch-only` / `eco-css` 或暂停。

### 4. 可插拔硬件与工作流模块

所有模块均可在管理器「模块中心」页独立开关，关闭即卸载对应监听器：

- **系统 OSD 接管**：音量 / 屏幕亮度 / 键盘背光 / CapsLock 在胶囊下方以清透胶囊平滑呈现；
- **蓝牙、音频与外设**：蓝牙耳机/鼠标连接与电量弹出卡、音频输出切换与分应用混音、U 盘/移动硬盘即插即用与安全弹出；
- **电源与网络**：充电脉冲与 80% 电池上限护电开关、网络/VPN 状态变化轻提醒；
- **办公自动化**：下载目录实时进度上岛（`GFileMonitor`）、新截图预览与屏幕悬浮贴图（Pin）、GNOME 日历会议会前倒计时、低频降雨降温预警、GSConnect 手机联动、全屏场景静音与 2K/4K 宽屏胶囊自适应；
- **开发者长任务钩子**：支持一键安装 Bash / Zsh 钩子，命令运行超过 `15 s` 完成自动推送结果上岛。

---

## 仓库目录结构

```text
liquid-glass-studio/
├── extension/                    # GNOME Shell 50 ESM 扩展源码与编译后 GSettings Schema
│   ├── extension.js              # 扩展主入口与生命周期管理
│   ├── prefs.js                  # GNOME 原生扩展首选项入口
│   ├── core/                     # dynamicStyle, surfaceBinder, powerPolicy, bmsCoordinator, dropHubCoordinator
│   ├── effects/                  # Cogl GLSL LiquidLensOverlayEffect 光学液态透镜着色器
│   ├── island/                   # Dynamic Island 2.0 视图、逻辑、时钟让位、微工具条与各类事件 Provider
│   ├── shared/                   # 扩展内共享 presets.json
│   └── schemas/                  # org.gnome.shell.extensions.liquid-glass-studio.gschema.xml
├── app/                          # 独立 Python / GTK4 / Libadwaita 套件
│   ├── main.py                   # Liquid Shell 可视化配置管理器与实时预览
│   ├── preview_widget.py         # Cairo 交互式桌面预览画布
│   ├── settings_bridge.py        # GSettings / BMS / Shell Hook 桥接层
│   ├── drop_hub.py               # 华为风格边缘文件中转站 GTK4 窗口 UI
│   ├── drop_hub_dnd.py           # MIME 优先的 GTK4 Wayland 异步拖拽控制器
│   └── drop_hub_logic.py         # 中转站路径存储、state.json 恢复、URI/JSON 解码与安全打包
├── bin/                          # CLI 与桌面启动器
│   ├── liquid-shell              # 主管理器启动入口
│   ├── liquid-glass-studio       # 兼容别名启动器
│   └── liquid-ctl                # 开放 CLI 控制工具（推送卡片、进度、计时、局域网快传）
├── shared/presets.json           # 预设单源定义文件（安装/修改请保持与 extension/shared/presets.json 一致）
├── docs/ISLAND-API.md            # Session D-Bus 开放 Live Activity 接口文档
├── scripts/
│   ├── pack-ego.sh               # 打包 extensions.gnome.org 发布包
│   └── shell-hook.sh             # Bash / Zsh 长任务完成上岛钩子模板
├── tests/                        # gjs 逻辑测试与 Python 单元/DND/CLI 测试套件
├── install.sh                    # 编译 schema 并安装扩展/命令行软链接与桌面图标
└── uninstall.sh                  # 卸载脚本
```

---

## 环境要求

- **操作系统与桌面环境**：Ubuntu 26.04+ / GNOME Shell 50（推荐 Wayland，兼容 X11）
- **Python 与 GUI 依赖**：Python 3、PyGObject（`GTK 4`、`Libadwaita 1`、`Cairo` / `python3-gi-cairo`）
- **可选协同扩展**（按需配合，非强制）：
  - [Blur my Shell](https://github.com/aunetx/blur-my-shell)（建议 v78+，启用「同步 Blur my Shell」后自动接管底层管线并在首次同步前备份原设置，可随时还原）
  - [Dash to Dock](https://micheleg.github.io/dash-to-dock/)
  - [Dock Hover Preview](https://github.com/kaleabcodes/dock-hover-preview)
  - GNOME `apps-menu`（系统经典应用程序菜单）

---

## 安装、启用与日常使用

### 1. 安装

```bash
git clone https://github.com/lbg2002/liquid-glass-studio.git
cd liquid-glass-studio
./install.sh
```

`install.sh` 会自动编译 GSettings Schema，并将扩展软链到 `~/.local/share/gnome-shell/extensions/liquid-glass-studio@lbg2002.github.io`，同时安装 `liquid-shell`、`liquid-glass-studio`、`liquid-ctl`、`liquid-drop-hub` 到 `~/.local/bin/` 及系统应用启动器。

> **Wayland 会话首次安装 / 更新提示**：在 Wayland 会话下，GNOME Shell 仅在登录时加载扩展 JS 与 Schema；安装或更新代码后请**注销并重新登录桌面一次**，若尚未启用再执行：
> ```bash
> gnome-extensions enable liquid-glass-studio@lbg2002.github.io
> ```

### 2. 打开可视化设置管理器

在应用菜单搜索 **`Liquid Shell`** / **`Liquid Shell 液态桌面`**，或终端执行：

```bash
liquid-shell        # 或使用兼容命令 liquid-glass-studio
```

- 在「外观」页切换预设，若是从早期版本升级且本地 `dconf` 曾手动保存过旧版参数，建议点一次 **「iOS 27 清透冰晶」**（或恢复默认）以应用最新的顶栏不透明度（`38%`）与清透冰晶卡片配比；
- 在「灵动岛」页调整胶囊宽高、歌词滚动、展开卡片尺寸（默认 `640×104` / 字号 `18 px`）与各应用规则；
- 在「功能中心 / 模块」页自由开关各项硬件与文件模块、切换中转站吸附边缘（顶边/左侧/右侧）及「拖出后自动移出」。

### 3. 命令行工具 `liquid-ctl` 与开放 D-Bus API

`liquid-ctl` 可在任意脚本、CI 或终端中向灵动岛推送实时活动（完整 D-Bus 接口规范详见 [docs/ISLAND-API.md](docs/ISLAND-API.md)）：

```bash
# 推送一条通知/状态卡片，停留 10 秒
liquid-ctl push build --title "编译完成" --body "release 包已生成" --ttl 10

# 更新任务进度（0.0 ~ 1.0）
liquid-ctl progress dl --title "下载镜像" --subtitle "42.3 MB/s" --value 0.65

# 开启 5 分钟倒计时（支持 1 ~ 600 秒）
liquid-ctl timer focus --title "专注计时" --seconds 300

# 清除活动 / 查询运行状态
liquid-ctl clear build
liquid-ctl status

# 临时开启单次局域网 HTTP 下载分享（非加密 HTTP，传完或超时自动退出）
liquid-ctl share ./report.pdf --timeout 120

# 安装 / 卸载 Bash & Zsh 长任务上岛钩子（>=15s 自动提醒）
liquid-ctl hook-install
liquid-ctl hook-uninstall
```

---

## 打包与卸载

```bash
# 打包纯扩展发布包到 dist/liquid-glass-studio@lbg2002.github.io.shell-extension.zip
./scripts/pack-ego.sh

# 彻底卸载扩展与命令行入口
./uninstall.sh
```

---

## 测试与排查说明

### 运行测试套件

```bash
glib-compile-schemas --strict extension/schemas
find extension -name '*.js' -print0 | xargs -0 -n1 node --check
/usr/bin/python3 -m py_compile app/*.py bin/liquid-ctl tests/*.py
gjs -m tests/test_island_logic.js
gjs -m tests/test_power_policy.js
/usr/bin/python3 tests/test_app_bridge.py
/usr/bin/python3 tests/test_liquid_ctl.py
/usr/bin/python3 tests/test_drop_hub.py
```

### 常见问题排查

- **修改设置或更新仓库后顶栏/灵动岛没变化**：Wayland 桌面需注销并重新登录让 GNOME Shell 重载扩展；若是视觉对比度偏低，打开 `liquid-shell` 重选一次 **「iOS 27 清透冰晶」** 即可刷新旧缓存键值。
- **排查特定软件拖入中转站的 MIME 格式**：可在终端带上调试环境变量独立启动中转站查看该应用宣称的拖拽格式：
  ```bash
  LIQUID_DROP_HUB_DEBUG=1 /usr/bin/python3 app/drop_hub.py --edge top --managed
  ```
- **查看 GNOME Shell 扩展运行日志**：
  ```bash
  journalctl -f /usr/bin/gnome-shell
  ```

---

## 开源协议

本项目基于 **GNU General Public License v3.0 (GPL-3.0)** 发布，详见 [LICENSE](LICENSE)。

### 2.1 候选版待机样式
鲸游（原 fish 设置兼容）、彩色天气（无表情）、个性签名（文字、颜色、粗体）、律动、极简和隐藏。鲸游默认 46 秒完整周期、10 Hz 位置更新，支持 30–90 秒；减少动态效果或省电时静态显示。通知玻璃样式保持不变。

### 2.2 晨昏气象岛（候选）
在天气位置输入 `上海 闵行` 或中央气象台城市预报 HTTPS 网址；自动源优先 NMC，海外 Open-Meteo，wttr.in 备用。实况及七天来自 NMC 网站公开接口（非官方开发者 API，个人非商业使用，遵守 https://www.nmc.cn 网站声明）。分时数据在同省同名站点地理匹配时由 Open-Meteo 补充并注明来源；不把历史观测当预报。可选择左/右侧信息、晨昏渐变和悬浮实况/小时/七天。
2.2 RC2：设置中选择省份→加载区县→选中站点→应用站点。按中央气象台站点编号查询；缺测天气文字时尝试 img 编码，仍缺测则显示实况未报而非预警符号。

2.2 RC3：天气胶囊仅显示站点简称；主天气状态不加预报后缀，数据来源保留在详情。分时预报优先解析同站点 NMC 页面，缺失时尝试精确地区 Open-Meteo；AQI 缺失时尝试 NMC 同站点独立接口，不伪造缺测数据。页签始终可点击。


### 2.3 Agent CLI 候选版
新增 config/idle/theme/notify/activity/island/weather/tool/capabilities/doctor；旧命令不变。使用 [CLI 文档](docs/CLI.md)、[Agent API](docs/AGENT-API.md) 和 [本地智能体技能](skills/liquid-island/SKILL.md)。该候选版尚需 GNOME 50 真机验收；双向问答与自定义组件卡片留待下一阶段。


### 2.4 智能体双向交互（候选）
新增 `ask confirm/choice/input/approve`、`card show/update` 和 `watch`。使用原生玻璃卡片、声明式组件和令牌隔离的等待接口，无新增常驻服务。按钮仅返回事件，不执行命令。详见 [CLI](docs/CLI.md) 与 [Agent API](docs/AGENT-API.md)。GNOME 真机验收及远程桥接仍未完成。


### 2.5 智能体生态（候选）
提供本地 Python SDK、按需 stdio MCP、可撤销和限时的授权档案。默认无授权，不增加监听端口或常驻服务。详见 [MCP 接入](docs/AGENT-MCP.md)。云端智能体仍需可信本地宿主；不包含远程中继。


### 2.6 智能体管理中心（候选）
设置新增「智能体」页面，管理限时授权、MCP 进程状态及仅含元数据的操作记录；文件中转站新增打开所在文件夹。详见 [Agent Center](docs/AGENT-CENTER.md)。尚未接入云端远程桥接。


### 2.7 本地智能体接口与集成（候选）
SDK/MCP 优先使用进程内 Gio，兼容旧环境。设置中提供三种本地智能体 Skill 安装、Codex/ZCode MCP 注册、DSH Profile 配置片段、长期授权。详见 [本地集成](docs/LOCAL-INTEGRATION.md) 和 [开发任务](docs/tasks/local-agent/README.md)。Rust 重写及实际客户端验收尚未完成，不含远程桥接。

### 2.8 本地集成完善（候选）
新增按需 MCP 环境安装、ZCode stdio 兼容修复、进程内参数解析复用、活动句柄容量改进。仍无远程服务或新增常驻进程。详情见 [本地集成](docs/LOCAL-INTEGRATION.md)。

### 2.9 智能体任务聚合（候选）
多任务胶囊聚合、阶段状态、原生清单组件、静默续期去重、会话正常退出清理。详见 [Agent Workspace](docs/AGENT-WORKSPACE.md)。

### 2.9.1 实验性轻量 MCP
可选 `liquid-agent serve-lite --profile codex`，无需 MCP SDK 虚拟环境（仍需系统 Gio）。原有 `serve` 保持默认；详见 [MCP Lite](docs/MCP-LITE.md)。

可选本地任务 Hooks：`liquid-agent hook plan codex` 或 `zcode` 生成配置，显式授予 hooks + display 后启用。见 [LOCAL-HOOKS](docs/LOCAL-HOOKS.md)。不读取或保存任务正文。

### 2.9.2 本地一键集成（候选）
支持显式切换 MCP Lite / 标准模式及安装卸载 Codex、ZCode 自动联动。保留原有权限、配置和默认标准模式；无需新增常驻进程。

### 2.9.3 维护与长任务（候选）
关于页面主动检查正式 Release 并暂存，终端确认后切换和回滚；可选长任务事件续期。详见 [维护文档](docs/MAINTENANCE.md)。

### 3.0 发布
通过 CI 后发布 GitHub Release 与 SHA256SUMS。新增关于页面安装更新及回滚（Git 安装方式）；旧版本需一次引导更新。真机 GNOME/智能体、功耗验收仍待完成，详见 [发布说明](docs/RELEASE-3.0.md)。

### 3.0.1 修复
默认仅 MCP 主动触发，旧自动联动暂停；交互选项结构与原生操作容器、NMC 分时日期解析、系统 Python 诊断及 GNOME 对象销毁保护。更新后注销重登，智能体需重新打开。详见 [发布说明](docs/RELEASE-3.0.1.md)。
