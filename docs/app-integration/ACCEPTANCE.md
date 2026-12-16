# 测试、验收、排障和发布

## 执行约定

每个用例记录基线与候选 SHA、包编号、输入、期望、实际、命令、退出码、环境和证据。pass 只覆盖已完成的层级。fail 为实际不符合，blocked 为缺执行条件，inconclusive 为数据不足，planned 为尚未执行。未实现的功能不能标成通过。每个适配器、浏览器包型和屏幕组合单独记录，禁止只填总计。

### 复现基线

在独立干净检出、临时用户配置和专用测试会话执行。完整命令以 [CI](../../.github/workflows/ci.yml) 为准。以下是定向子集，不包含完整 MCP、桌面和发布验证。不要在用户当前登录桌面直接重复重载扩展。

```bash
set -euo pipefail
git rev-parse HEAD
git status --short
glib-compile-schemas --strict extension/schemas
find extension tests -name '*.js' -print0 |
  while IFS= read -r -d '' f; do node --input-type=module --check < "$f"; done
/usr/bin/python3 -m py_compile app/*.py sdk/liquid_island/*.py bin/liquid-ctl bin/liquid-agent tests/*.py
for name in island_logic download_model activation_logic agent_protocol agent_cards weather_model banner_guard power_policy; do
  gjs -m "tests/test_$name.js"
done
GSETTINGS_BACKEND=memory /usr/bin/python3 tests/test_app_bridge.py
for name in agent_sdk maintenance local_integrations agent_hooks mcp_lite hub_pins pinplan_reader; do
  /usr/bin/python3 "tests/test_$name.py"
done
for name in activation_dbus agent_dbus agent_interaction_dbus agent_hooks_dbus direct_transport; do
  dbus-run-session -- /usr/bin/python3 "tests/test_$name.py"
done
dbus-run-session -- gjs -m tests/test_agent_renewal.js
dbus-run-session -- xvfb-run -a /usr/bin/python3 tests/test_activation_settings.py
dbus-run-session -- xvfb-run -a /usr/bin/python3 -X faulthandler tests/test_drop_hub.py
```

新测试按包加入同一工作流。纯 GJS 用 `gjs -m tests/test_lb_*.js` 的单文件形式逐个运行，浏览器逻辑用 `node tests/test_lb_browser.mjs` 等独立入口，Python 总线用 `dbus-run-session -- /usr/bin/python3 tests/test_lb_bus.py`，GTK 加 xvfb-run。上述新文件必须随实现提交，不能用空文件或有条件吞错制造绿色结果。需要实际桌面的任务另建受控验证，产出脱敏报告，缺设备时明确阻断对应发布范围。

## 验收矩阵

2026-12-16 用户排除 LB-11、LB-12：A03/A05/A06 中新增下载控制及完成文件入口、自动交接场景不适用本次新增能力；A07 仅保留原 Hub 回归，不宣告新交接验收。其余安全、资源与只读下载验收不变。

### A01　基线兼容

用相同旧设置对比 v3.2.2、候选关闭、新增模块缺依赖。首次登录、首次通知、连续通知、分组、置顶、静音、勿扰、免打扰时的用户点击、悬停进入退出、时钟、媒体滚动与拖动、天气地点/小时/周、待机、快捷工具、OSD、玻璃、BMS、Dock、日夜切换、主题、原 API 和应用内更新逐一记录。首条只弹一次，不闪动或直接消失，关闭新增模块后原功能仍工作。旧 schema 与新管理器不匹配时提示升级，不阻断加载。

### A02　资源与稳定性

用假时钟和真实生命周期分别做启停 100 次、快速切换、启动中禁用、组件异常、owner 更替、锁屏解锁、休眠恢复、注销再登录。模拟迟到信号与异步结果，检查新代状态不被改写。资源计数回基线，零遗留 Host、监听、I/O、source、动作、克隆和导出对象。浏览器扩展停用单列确认。任何 Shell 崩溃、桌面无法操作、登录失败或重复报已销毁 Actor 均为阻断项。

### A03　信任与隐私

执行 [安全用例](SECURITY.md)。至少使用两个真实唯一连接、一个未配对来源和一个已撤销来源。比较旧列表、普通广播、运行状态和日志中的合成敏感标记。测试 16384/16385 字节边界、截断、重复键、错误 UTF-8、未知动词、超深 JSON、相同 requestId 不同内容与 1000 条/s 洪峰。边界内合法请求可处理，超限明确拒绝。用户撤权后不再派发，未验证输入绝不触发窗口、文件或安装动作。

### A04　激活和动画

至少两应用各两窗口、轻笺两条不同 UUID、另一个冒用 desktopId 的客户端。测试已在前台、最小化、隐藏、新启动、换工作区、同名、请求后销毁、超时、连续双击和用户切焦。逐项记录原动作次数、目标身份、前后矩形、置顶、额外通知数和克隆数。正确目标最多激活一次，误激活 0，额外重复通知 0，位置/大小/置顶不被扩展修改。

真机至少单屏与横竖双屏，建议 2560×1440 横屏 + 1080×1920 竖屏，左右互换、负坐标、100%/125%/150% 混合缩放、拔插、全屏和面板位置变化。测四种动画、100/220/400 ms、全局及应用覆盖、系统关闭动画、电池和极省。无明确身份时只保留原动作。

### A05　下载真值与仲裁

| 输入序列 | 必须观察到 |
|---|---|
| done=4 MiB → 6 MiB，间隔 2 s，total=10 MiB | 60%，估算 1 MiB/s，估算剩余 4 s，源为浏览器 |
| total 为 -1、0、null、非安全整数，或 done>total | 不显示百分比，不用文件大小代替，不显示无依据 ETA |
| done 等于 total 但状态仍 in_progress | 不提示完成，不产生中转 |
| Gio 临时文件 → 浏览器快照 → rename → complete，及全部相反次序 | 强关联时同一张卡、最多一次开始和一次终态，置顶不丢 |
| 两个配置下载同名文件、未知临时名、另存到其他目录、目录被删除和重建 | 不误合并、不跨任务控制，原监控恢复，弱候选不弹两次 |
| 端口中断 → 本地继续写入 → 新会话恢复 | 即时去掉浏览器控制和旧百分比，重连不重复通知 |
| 取消/失败后旧回调或迟到 rename，完成后重复 ACK | 不复活、不假成功、不重复交付 |
| 连续 60 s 高频进度、32 项并发、暂停全部、秒完成 | Δ 窗内有界且不饿死，最后进度不会覆盖终态，空闲停止查询 |

### A06　浏览器实机

使用自有测试下载与隔离配置，按 [包型矩阵](BROWSER_BRIDGE.md) 逐行执行。每行附浏览器精确版本、安装源、扩展发布渠道、Host 版本、桌面服务版本、测试事件数与退出计数。依次验证清单缺失、合法/错误来源、用户拒绝、未知长度、部分中断、续传、取消确认、完成定位、危险文件、worker 被回收、Host 崩溃、浏览器退出和设置撤销。保持浏览器沙箱正常，不开调试端口。无活跃任务时 Host 数为 0。页面模块单测仅下载权限下无法取网页元数据，页面主动分享后关闭标签或切换文档立即失效。

### A07　Hub 和文件管理器

准备 0/1/30/31 项、重复项、Unicode 长名、置顶项、损坏链接、被换目标、不可访问文件和另存目录。验证托管和独立启动、旧版 Hub、额外 FD 缺失、批次重发、用户反复开关、右键多选、定位回退。确认逐项状态、无误删原件、无第二个 GTK 进程、无跨窗口拖放退化。顶部横排、侧边竖排、半透明、短名称和提示、窄入口、磁吸拖动、钉住、连续收集、选中组拖出、恢复与复制品过期逐项对比。

### A08　日历

用可删除的本地测试日历，禁止在真实会议中写测试。构造同 UID 不同来源、重复系列取消一次、改期一条、全天跨两天、跨午夜、夏令时切换、改系统时区、离线同步、过期快照及只读源。打开 GNOME 日期菜单翻月，验证共享范围无意外更改、每实例最多一次提醒、更新删除及时、冷启动无假空列表。原五分钟提醒无退化。编辑要有确认、冲突保护和读回，无法映射时仅打开应用。

### A09　媒体、消息和系统任务

两个独立播放器加一个浏览器，测缺 CanSeek、禁止控制、Rate 变化、曲目切换时拖动、封面缺失、同名换主、暂停和退出。只向相应 owner 发送允许操作。以测试通知验证原生深链接和失败不重复启动。验证 PackageKit 未运行、错 UID、未知进度、终态先到及错误同步。Nautilus 原操作无干扰，无数据时无百分比或虚假未读数。

### A10　公开接口和本地智能体

旧 1.3 客户端对新版、协商客户端对旧版、两个 SDK 会话、标准与 Lite MCP 分别跑。测试 Python 训练回调、失败退出、用户取消、多任务、选择/多选/表单/输入、拒绝、超时、主动关闭、等待断开、generation 轮换、重复结果和受限输出。保留一问一答、未决不批准、清卡不杀任务、无自动 hooks。ZCode、Codex、DSH、PinPlan 和 IntentOS 分开写实测，不以本地握手代替实际宿主。

### A11　设置、安装与撤销

Xvfb 验证逻辑，实际桌面验 580 px 最小宽度、920 px 断点两侧、字体放大和中英文名称。搜索、分类、无效开关、关闭、过期、移除、断联、权限拒绝、修复冲突和重置均要可区分。进入、切页、关闭 100 次，信号数、遥测计时器和异步操作回基线。导入恶意偏好不能开权限，旧主题、授权和自定义文件不被覆盖。

### A12　资源实测

逐项运行 [POWER_BUDGET](POWER_BUDGET.md) 的 A–F 对照、CPU 唤醒、功率计量、延迟、并发、单发/复用、8 h 与 24 h 测试。报告原始值、差值、统计窗口、缺测项与对照噪声。超预算附归因、替代实现和复测，不允许删样本或改口径。测不出差异不能写成零开销。

### A13　安装、发布和回滚

1. 在隔离用户与临时 Git 克隆验证全新安装、升级、纯扩展包、Release 源码包、缺 Python/缺 Host、手改清单和卸载。纯扩展包没有管理器也必须能登录。归档不能要求用户拥有开发环境。
2. 旧版到候选版验证清单版本协商、干净 Git、标签变更、脏树、已暂存 SHA 不一致、更新中断、schema 编译失败、应用仍开、旧 Host 未退出和恢复。更新前先停止新会话与组件并核对在用资源。维护助手只按用户明确确认执行。保持不强推、不清用户改动、不自动重启 GNOME 的行为。
3. **正式升号前**在候选提交完成 CI 与真机证据审查。现有 main push 会发布尚不存在的版本，先以旧版本引入发布保护，再用独立升版提交。建议 publish 先判断已有 Release，再要求本次版本的验证清单、候选 SHA、各适配器默认值、CI 链接、桌面结果、性能/安全证据和回滚记录。清单缺失或关键项未通过时禁止创建 Release，旧版本文档提交正常测试。
4. 验证发布提交与已测候选的变更仅限经批准的版本字段、发布说明和证据。运行代码、清单、依赖、安装脚本、CI 或其他内容变化需重验。新版本同步 metadata 的 version-name 和递增整数 version，生成 docs/RELEASE-版本.md。保留 test → candidate archive → publish 依赖、最小权限和串行发布。SHA256SUMS 仅校验完整性。
   发布清单的每项 acceptance 记录必须包含 result=pass、candidate（完整候选 SHA）、evidence（候选提交中 docs/app-integration/evidence/ 下的普通 Markdown 文件）、sha256（该 Git blob 的原始字节 SHA-256）、environment（os、session、method 非空字符串）。先归档证据再确定最终候选 SHA；清单绑定该 SHA，不要求文件自引用自身提交。guard 校验候选 blob 与默认关闭的 bridge 开关、空源及适配器列表。哈希与环境字段只证明引用完整性，不证明实测真实性，仍须人工复核；禁止以合成 fixture 作为正式证据。
5. 发布后核对标签目标、归档前缀、校验和、latest 与应用内发现。受支持的干净 Git 安装用关于页检查、暂存、复核目标、退出组件、安装、注销登录后启用。回滚同样先退出，使用原维护回滚记录并复核 schema、旧配置和 Host。归档或自定义远端按旧版支持范围手动还原，不能强行切换。保持旧标签和 Release 不可变。

## 日常诊断

先在用户自己的已登录会话只读确认如下项目。测试命令为现有入口，禁止把报错原样复制到公共日志。

```bash
/usr/bin/python3 bin/liquid-ctl capabilities --json
/usr/bin/python3 bin/liquid-agent list
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.NameHasOwner io.github.lbg2002.LiquidShell
```

| 现象 | 依次检查 |
|---|---|
| 找不到接口 | 用户会话、扩展启用状态、island-enable-dbus-api、实际 capabilities、更新后是否重新登录。没有 app-bridge-v1 的旧版属于预期 |
| PyGObject 或 schema 失败 | 系统 /usr/bin/python3、python3-gi、仓库 schema 是否严格编译、安装软链接是否指向当前检出 |
| 只有文件大小 | 实际浏览器包型、扩展与 Host 是否分别安装、授权、端口、totalBytes 和目录关联状态。未知长度不修成假比例 |
| 暂停后按钮消失 | 核对 15 s 宽限、执行权限和连接 owner，回到浏览器继续。不得通过重试制造常驻 |
| 出现重复卡片 | 对比匿名 viewId、来源代次、rename 顺序、匹配强度以及 _card 前后的 toast 计数 |
| 模型能发现工具但无法执行 | 核对真实 profile、scope、generation、宿主实际加载与当前会话，拒绝后不得改用 CLI 冒充成功 |
| 桌面不稳定 | 先停新增路径。无法操作时在可用终端或独立会话禁用本扩展，保留必要脱敏证据，恢复已验证版本后再做隔离复现 |

验收记录格式见 [STATUS](STATUS.md)。没有正式发布授权时只到候选验证，不创建标签或发布包。
