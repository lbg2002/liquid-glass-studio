# 接口证据与可行性

核查日期 2026-12-16。资料中的“已确认”仅说明上游存在接口或本仓已有实现。GNOME 50.0 源码用于核查主版本语义，Ubuntu 打包补丁、实际小版本、浏览器渠道和桌面权限均需记录实测。每项的“实验”通过后只能提升对应版本组合。

| 能力 | 结论 | 依据与实施限制 |
|---|---|---|
| 已收字节、总量、真实状态、暂停/续传/取消 | 已确认可行，需组件 | [Chrome Downloads](https://developer.chrome.com/docs/extensions/reference/api/downloads) 定义 DownloadItem、search 和动作。按 bytesReceived / totalBytes 计算，totalBytes 未知可为 -1。fileSize 可能为解压后大小 |
| 持续字节推送、直接网速 | 当前不支持作为通用事件 | Chrome onChanged 排除 bytesReceived 和 estimatedEndTime。[Firefox onChanged](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/downloads/onChanged) 也排除 bytesReceived。[Firefox DownloadItem](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/downloads/DownloadItem) 字段可选。只在任务活跃期间采样 |
| 打开文件、定位文件、返回指定下载 | 部分确认，需实验 | Chrome show(id) 定位文件，open(id) 需要 downloads.open 和用户手势。岛点击经 IPC 后不假定满足手势。Downloads API 未提供通用“选中下载页某行”方法 |
| MV3 与 Native Messaging | 已确认可行，需安装 | [消息协议](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)、[工作线程生命周期](https://developer.chrome.com/docs/extensions/develop/concepts/service-workers/lifecycle)、[顶层事件注册](https://developer.chrome.com/docs/extensions/develop/concepts/service-workers/events)。单发每次启动 Host，端口持有 Host，Chrome 105 起 connectNative 可维持 worker。断开后桌面没有该通道主动唤醒浏览器的保证 |
| Firefox / Edge | 需组件，有兼容风险 | [Mozilla Native messaging](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging)、[Firefox 清单与路径](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_manifests)、[background](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json/background)、[Edge Native Messaging](https://learn.microsoft.com/en-us/microsoft-edge/extensions/developer-guide/native-messaging)。Firefox 使用 Gecko ID、allowed_extensions 与事件后台，Edge 核对发布渠道 ID、清单位置及参数 |
| 当前网页 | 可选授权，需实验 | [activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) 为用户调用扩展后临时权限。[Tabs API](https://developer.chrome.com/docs/extensions/reference/api/tabs) 的 tabId 与 MPRIS trackId 无通用映射。跨导航、隐身与重启不保留授权 |
| Ubuntu Snap / Flatpak | 有兼容风险，逐包验证 | [Ubuntu Firefox Snap 试验记录](https://forum.snapcraft.io/t/call-for-testing-native-messaging-support-in-the-firefox-snap/31055) 是历史个案。[Flatpak 上游代理说明](https://github.com/flatpak/xdg-native-messaging-proxy/blob/main/README.md) 说明通用代理的安全代价。不可据此推定 Chromium Snap、所有 Firefox 或全体 Flatpak 可用，不自动安装通用代理 |
| GNOME CalendarServer | 已确认有共享接口，存在版本风险 | [50.0 服务实现](https://github.com/GNOME/gnome-shell/blob/50.0/src/calendar-server/gnome-shell-calendar-server.c#L877-L949) 对整个 App 改 since/until，force_reload 可触发刷新。[Shell 消费端](https://github.com/GNOME/gnome-shell/blob/50.0/js/ui/calendar.js#L303-L378) 自己请求区间。不能占用它做长期独立视图 |
| 日历数据完备性 | 当前共享信号不保证 | [XML](https://github.com/GNOME/gnome-shell/blob/50.0/data/dbus-interfaces/org.gnome.Shell.CalendarServer.xml) 仅列 HasCalendars 属性，服务的[内嵌定义](https://github.com/GNOME/gnome-shell/blob/50.0/src/calendar-server/gnome-shell-calendar-server.c#L45-L67) 还列 Since/Until。[发送代码](https://github.com/GNOME/gnome-shell/blob/50.0/src/calendar-server/gnome-shell-calendar-server.c#L366-L396) 的 extras 为空。不可由零点起止推断全天，也不能保证新监听者收到存量快照 |
| EDS 选源、视图、重复、读写 | 已确认库接口，需依赖与实验 | [ESourceRegistry](https://gnome.pages.gitlab.gnome.org/evolution-data-server/libedataserver/class.SourceRegistry.html)、[get_view](https://gnome.pages.gitlab.gnome.org/evolution-data-server/libecal/method.Client.get_view.html)、[ClientView](https://gnome.pages.gitlab.gnome.org/evolution-data-server/libecal/class.ClientView.html)、[实例展开](https://gnome.pages.gitlab.gnome.org/evolution-data-server/libecal/method.Client.generate_instances_for_object.html)、[创建](https://gnome.pages.gitlab.gnome.org/evolution-data-server/libecal/method.Client.create_object.html)、[修改](https://gnome.pages.gitlab.gnome.org/evolution-data-server/libecal/method.Client.modify_object.html)。核对 GI 可用性、后端只读和服务唤醒。仅在受控路径异步调用 |
| 打开 GNOME Calendar | 需实验 | [50.0 gcal-application.c](https://github.com/GNOME/gnome-calendar/blob/50.0/src/gui/gcal-application.c#L63-L82) 有 date 和 uuid 参数。日历服务器的复合 ID 不等于客户端 UUID，验证前只开放日期或应用 |
| 文件定位和右键 | 已确认，菜单需组件 | [FileManager1](https://wiki.freedesktop.org/www/Specifications/file-manager-interface/)、[Nautilus 50 标准 XML](https://github.com/GNOME/nautilus/blob/50.0/data/freedesktop-dbus-interfaces.xml)、[MenuProvider](https://gnome.pages.gitlab.gnome.org/nautilus/iface.MenuProvider.html)。其他管理器按 ShowItems 可用性降级 |
| 旁观 Nautilus 全局操作 | 当前未发现稳定公开进度订阅，不建议实现 | [50.0 FileOperations2](https://github.com/GNOME/nautilus/blob/50.0/data/dbus-interfaces2.xml) 有 CopyURIs、MoveURIs 等发起方法及 UndoStatus，没有全局进度信号。[内部 ProgressInfo](https://github.com/GNOME/nautilus/blob/50.0/src/nautilus-progress-info.c) 与插件公开 API 分离。不能重放复制来观察进度 |
| 媒体 | 已确认，能力依播放器而异 | [MPRIS Player](https://specifications.freedesktop.org/mpris/latest/Player_Interface.html)、[Root](https://specifications.freedesktop.org/mpris/latest/Media_Player.html)。Position 不持续发 PropertiesChanged，Seeked 表示跳转。Raise 没有通用标签身份 |
| 通知、商店和更新 | 有条件可行 | [通知规范](https://specifications.freedesktop.org/notification/latest-single/) 支持动作及可选提示，不是通用聊天未读 API。[PackageKit 事务](https://packagekit.freedesktop.org/doc/dbus-org.freedesktop.packagekit1.Transaction.html) 与[事务列表](https://packagekit.freedesktop.org/doc/class.TransactionList.html)可用于核对事务属性与结果，仅覆盖该后端。Snap、Flatpak、其他前端不可混称同一事务 |
| 研发和文档工具 | 需可选插件 | [VS Code API](https://code.visualstudio.com/api/references/vscode-api) 可接保存、任务及进程事件。[LibreOffice UNO](https://api.libreoffice.org/docs/idl/ref/interfacecom_1_1sun_1_1star_1_1document_1_1XDocumentEventListener.html) 能监听文档事件。具体 WPS Linux 版本、归档工具和私有客户端缺少本次可核实的统一接口，先做主动上报 |
| 身份、进程与生命周期 | 已确认基础机制，认证强度需验证 | [D-Bus 规范](https://dbus.freedesktop.org/doc/dbus-specification.html) 的唯一名、NameOwnerChanged、GetConnectionCredentials 提供连接属性。[GNOME 扩展规范](https://gjs.guide/extensions/review-guidelines/review-guidelines.html) 要求清理资源。连接属性不能单独证实程序品牌或用户意图 |

## 技术选择

| 位置 | 采用 | 成本和切换条件 |
|---|---|---|
| Shell | 原 GJS、Gio/GLib、St/Clutter、会话总线 | 只留有界事件、状态、路由和视图。导入大型模块、文件解析、云同步、压缩和阻塞调用均移出 Shell |
| 管理器 | 现有 Python、PyGObject、GTK4/Libadwaita | 复用导航、异步探测、备份和私有授权文件。窗口关闭即结束页面监听 |
| 浏览器 | WebExtensions，Chromium MV3 与 Firefox 单独清单 | 共享字段清洗与状态逻辑，后台、权限、原生主机注册和生命周期分别测 |
| 临时 Host | 先以系统 Python 做参考实现，Rust 作为同协议候选 | 参考实现可复用 Gio。实测冷启动、峰值/稳态 PSS、活动 CPU、依赖体积、架构构建、漏洞修复和回滚。满足同一安全测试且收益可复现才选择 Rust。源码归档不能假定附带二进制 |
| 研发程序 | Python SDK、已有 CLI，JS 客户端按需连接 | 禁止每条进度起 CLI。只发布业务阶段或合并后的数据，程序退出释放连接 |

不引入数据库、WebView、额外应用服务器或全局插件加载器。验证依据采用“接口存在 → 受控实验 → 指定版本真机验收”三级，任何一层缺失均记录限制。
