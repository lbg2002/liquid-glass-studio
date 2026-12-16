# 管理器的应用联动中心

## 页面接入

沿用 GTK4 / Libadwaita、中文标签和当前主题。修改 `app/main.py` 时一起更新顶部下拉、侧栏模型和 ViewStack。建议在“智能体”前插入“应用联动”，抽出同一份有序页面元数据，避免 index 偏移。新增 `app/integration_center.py` 惰性构建，明确区分 integrations、agents、about 三个分支。复用 920 px 断点，580 px 最小宽度时将操作收进菜单，预览默认折叠。不要沿用概览页的 5 秒刷新器。

| 层级 | 常驻内容 | 交互 |
|---|---|---|
| 页首 | “应用联动”总开关、运行中数量、更多菜单 | 关闭即撤权和释放新增资源。菜单提供“测试连接”“恢复联动默认值” |
| 列表 | 本地应用图标、名称、一个状态、活动数、独立开关 | 搜索中文名、别名和 desktop ID，按浏览器、系统、媒体、办公开发、本地智能体分类，可筛选已启用和有问题 |
| 详情 | 状态摘要、可用能力、分组权限、功耗、组件 | 展开才展示依赖、来源、兼容性、最近自检时间和解决办法。无效能力显示一行原因 |
| 安装确认 | 组件来源、清单目标、申请的权限、可恢复项 | 预览后执行、取消、重试。不能静默安装商店扩展或扩大沙箱权限 |
| 诊断 | 版本、状态码、原因、丢弃计数 | 复制脱敏摘要，默认不列 URI、账号、标题或令牌 |

### 状态表示

把 installed、configured、authorized、transport、activeCount、lastProbe 和 reason 分开存。不可用优先级依次为关闭、缺应用、缺组件、不兼容、未授权、服务不可达、待命、已连接、运行中。已订阅原生服务用“已订阅”，不复用 Host 文案。启动中短暂显示“正在连接”。探测过期显示“待检测”。主进程退出后本地偏好仍在，状态显示“灵动岛未运行”。

| 真实情况 | 主行示例 | 操作 |
|---|---|---|
| 只安装清单 | Chrome　待浏览器确认 | 打开配对说明 |
| 自检曾通过，当前无端口 | Chrome　待命 | 测试连接 |
| 握手有效且有 2 项活动 | Chrome　下载中 · 2 | 查看详情 |
| 连接断开、原目录监控有效 | Chrome　仅文件监控 | 查看原因 |
| 包型不支持 | Chromium　当前安装方式不支持 | 查看兼容性 |
| 仅系统通知 | 微信　系统通知 | 跳转原通知规则 |
| 撤销已送达 Shell，浏览器未确认 | Chrome　桌面已关闭 | 完成浏览器端停用 |

页面可见时订阅一次状态修订和 name owner，取一次快照。若 revision 跳跃或 owner 变化才重取。切页立即断订阅、取消任务并禁止晚到响应覆盖新选择。手动自检使用一次性授权或临时挑战，5 s 超时，验证后退出，不能凭 Host 文件存在显示已连接。浏览器侧需用户从扩展页测试，不能由本机自行伪造来源。

## 权限示例

以下为用户主动完成 Chrome 配对后的示例，新增功能首次安装均默认关闭。

| 选项 | 示例值 | 约束 |
|---|---|---|
| 启用联动、显示实时状态 | 开 | 需下载读取权限与组件就绪 |
| 显示文件名 | 关 | 只显示“浏览器下载”，分享或锁屏时强制隐藏 |
| 关联下载目录 | 开 | 单独确认短期路径匹配，不开放路径读取给其他客户端 |
| 控制下载 | 关 | 再授权后只显示当时可执行的动作 |
| 完成与异常提醒 | 开 | 仍遵循勿扰、静音和隐私。不会修改全局原生通知偏好 |
| 从岛打开、定位文件、打开文件 | 独立开关 | 不授予任意窗口控制或任意文件执行 |
| 手动加入中转、完成后自动加入 | 关、关 | 自动加入需要手动权限、安全根、风险检查和中转站运行 |
| 主动分享当前网页 | 关 | 独立模块，历史、Cookie 和正文不提供设置 |
| 更新策略 | 跟随系统 | 应用只能更省电，不能绕过供电上限 |

其他应用按能力交集显示。日历有来源多选、隐藏标题、提醒提前量、写入授权和重复范围确认。媒体有播控、返回播放器和封面策略。开发程序有控制和输出。动画复用原“应用唤起与动画”组件及规则，链接到同一份设置。系统默认和无额外动画不关闭系统动画。单应用仅覆盖选择的字段，其余继承全局。

## 拟议配置与迁移

主 schema 为 `extension/schemas/org.gnome.shell.extensions.liquid-glass-studio.gschema.xml`。新键全部待实现。不要修改旧用户的默认值。

| 新键 | 类型 / 默认 | 内容 |
|---|---|---|
| island-bridge-enabled | b / false | 只控制新增路径 |
| island-bridge-adapters | as / [] | 已选择的内建适配器 ID，最多 32 条，去重 |
| island-bridge-power | s / auto | auto、balanced、battery、eco 作为上限，实际取较省电者 |
| island-bridge-prefs | s / '{}' | 版本化非敏感偏好，最多 16 KiB UTF-8、32 项，仅布尔展示项与枚举 |
| island-activation-style-rules | as / [] | 拟议 desktopId=style，白名单 scale、liquid、slide、fade |
| island-activation-duration-rules | as / [] | 拟议 desktopId=整数毫秒，100–400，按原 desktopKey 规范处理 |

```json
{"v":1,"apps":{"browser.chrome":{"visible":true,"notify":true,"power":"auto"}}}
```

- `island-enable-downloads` 始终表示目录观察。`island-enable-mpris`、`island-enable-dbus-api`、`island-enable-calendar`、`island-enable-drop-shelf`、`island-activation-app-rules` 仍是原功能的唯一设置源。原页保留快捷入口或同键绑定，禁止双份真值。
- 权限、配对材料、根目录、来源 UID、profileRef 与运行快照不进新偏好。授权存储见 [SECURITY](SECURITY.md)。未授权时打开偏好只进入授权流程，取消后恢复。先写已确认的授权再切偏好，撤销反序先断执行权。多次点击用修订号防止旧结果回写。
- 同步检查 `extension.js::_readConfig`、设置 changed、`SettingsBridge.get_snapshot/import_config_json/reset_defaults`、扩展 ExportConfig / ImportConfig、`bin/liquid-ctl` 的 PRIVATE_KEYS、WRITABLE 和 SDK CONFIG_KEYS。将联动启用、选择与私密偏好排除出通用导入、主题、CLI 和 MCP 可写范围。扩展新增独立 import/export 排除集合，不能直接扩充同时控制 changed 的 SKIP_CONFIG_KEYS。未知配置版本不启用，旧 schema 缺键时显示“需更新组件”。
- 重置联动需列出影响，只清新增联动偏好并撤销相关配对，不动 Hub 数据、旧通知、天气、轻笺、agent grants 或系统设置。原全局重置需覆盖新增关闭动作并单独告知配对处理。用户可分别撤销授权、移除 Host 清单、停用浏览器扩展，均反馈未完成步骤。

## 组件维护

复用 `sdk/liquid_island/integrations.py` 的计划、旧摘要核对、原子替换和冲突拒绝思路。新组件独立保存所有权清单，按用户安装，不写系统路径。修复前检查路径、权限、版本、哈希和浏览器渠道。检测到手改时只显示差异，不能覆盖。卸载只移除仍与清单匹配的项目。更新器切换前先结束相关活动并确保版本可回退，旧 Host 遇到不兼容 API 直接退出。诊断页面不请求联网检查。
