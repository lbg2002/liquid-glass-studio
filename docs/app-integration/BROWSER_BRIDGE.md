# 浏览器桥接实施设计

本文为 LB-08 至 LB-14 的实现依据。优先交付 Chrome 和 Chromium 只读下载。先在可控的原生安装上验证标准链路，Ubuntu 常见 Snap 组合同时列为独立的必测项。成功一项不能推断另一项已支持。

> **本次只读范围**：按[范围变更](evidence/SCOPE-2026-12-16.md)排除 LB-11、LB-12。下文关于下载控制、完成后文件入口和自动交接的原始设计不属于本次交付或授权。

## 1. 组件与权限

| 拟议位置 | 内容 |
|---|---|
| `integrations/browser/shared/` | DownloadItem 清洗、状态规约、取样与合并、动作绑定、假时钟测试 |
| `integrations/browser/chromium/` | MV3 manifest、后台 worker、权限与配对页。Chrome、Chromium、Edge 各自生成清单 |
| `integrations/browser/firefox/` | Gecko 固定 ID、事件后台、Promise 和权限差异，复用 shared |
| `integrations/native-host/` | 独立 stdio 入口、限长解帧、真实来源检查、会话总线客户端、定向事件回传 |
| `app/browser_components.py` | 仅在管理页操作时检查或变更本项目拥有的文件 |
| `extension/island/bridge/downloads.js` | 任务到文件观察的关联、状态切换、一次性提醒和回退 |

浏览器侧下载模块仅请求 downloads、nativeMessaging 和确有需要的本地 storage。首次接入通过用户动作授权，能用可选权限时按需请求。downloads 本身可能同时允许读和控制，界面上“只读”是扩展、Host 与桌面三处共同实施的策略，不能宣传为浏览器强制的只读沙箱。关闭时优先移除可选授权。禁止默认申请 tabs、history、cookies、全站点 host_permissions、downloads.open、debugger 或内容脚本。私密窗口拒绝处理，清单支持时禁用隐身接入。

网页分享用独立可选模块或独立扩展 ID，用户明确触发 activeTab。下载版不依赖网页模块。单独开网页模块时不需要 downloads。身份按浏览器、发布渠道、扩展 ID、随机本地 profileRef 分区，不读取账号、配置目录、下载历史、Cookie、网页正文或来源 URL。

## 2. 连接与空闲

1. 浏览器扩展后台在脚本顶层同步声明需要的监听。安装和设置页负责授权，worker 唤醒后先检查本地启用位和有效权限。收到 onCreated 或已知任务 onChanged 才建立端口，首次可发最小 hello。不向宿主转发原始 DownloadItem。
2. 浏览器发起 `runtime.connectNative("io.github.lbg2002.liquid_bridge")`。一条端口服务一个已配对扩展实例的并发任务。Host 先检查来源、桌面开关与配对，再走 [注册](CONTRACTS.md)。未获准之前只传协议和挑战，不传名称、路径、任务内容。不要以启动了 Host 判断连接成功。
3. 每次开启、恢复或 worker 重建只做一次有理由的在途恢复。优先只查本地保留的活动 ID。若需发现跨重启的活跃任务，用户开启恢复并在启动事件中限定 `search({state:"in_progress",limit:32})`，过滤隐身、已删除和不属于本会话的记录。禁止 search({})、定时全量扫描或每次休眠唤醒都恢复。无任务时不创建 Host。
4. 活跃下载期间复用端口。普通更新按桌面下发间隔合并。onChanged 收到暂停/中断/终态时对该 ID 立即校正，先取消未发普通批次。onErased 只表示记录消失，失去跟踪不等于取消或删除文件。
5. 最后一个任务结束立即停 progress 采样。只读 worker 在没有可运行任务时关闭端口；Host 保留最多 500 ms 的终态批次收尾窗口，遇到 EOF 即退出。所有任务暂停或可恢复中断时不保留控制端口。后续由浏览器恢复事件重新接入。无任务不留等待桌面点击的进程。
6. Host 对 stdin EOF、端口断开、服务 owner 改变、明确禁用和连续错误立即清理。异常时按 [生命周期](ADAPTERS.md) 有限重连。服务端拒绝和用户关闭不重试。worker 内存会丢失，只在必要时保存少量活跃 ID、配对引用和开关，完成后删除。不得依赖定时唤醒、心跳或开发者工具保持运行。

**关闭的实际边界**　桌面关闭先拒绝所有新会话，通知在线扩展本地停用并确认，关闭 Host。休眠中的独立扩展无法经断开的端口接收设置。下次外部事件只允许一次不带任务内容的状态协商，拒绝后扩展落盘停用，不得每次下载都重试。若严格要求从关闭瞬间起连探测进程和扩展事件注册也为零，须完成浏览器侧停用/移除或撤权并验证。管理器在此之前显示“桌面已关闭，浏览器端待确认”，严格 A02 不计通过。重新开启需用户从浏览器配对页触发，禁止桌面远程调试。

### 活跃下载的间隔协商（interval-v1）

供电变化不能依靠下一次进度确认：没有新增字节的下载可能长时间不发送快照。下载扩展在已配对的 connect 中请求 features: ["interval-v1"]；Host 只在 Shell 的 hello 明确声明后，才将它加入 register。下载会话取协商交集，不添加 scope，不改变 match-v1、页面预览或配对。Host 在注册前已订阅通过身份验证的唯一 owner。Shell 先清理失效会话，再向间隔发生变化的已协商会话定向发 BridgeEvent（type: interval，含 sessionId、epoch 和 minIntervalMs）；Host 核对后仅转发 v、op: interval、minIntervalMs。策略帧不当作快照 ACK、不续租，也不含下载身份或路径。

四种浏览器复用同一 worker。收到 500 / 1000 / 2000 / 5000 ms 策略后，从上次批采样时间重排**一个**截止；已逾期仅补一次当前状态，不重放积压。终态、撤权与断开不等待下一个间隔。没有新增电源订阅、轮询或后台保活。

升级顺序：先更新 Shell 和 Native Host，若来源摘要已变则按受信任入口确认修复。再重新加载下载扩展，按需重新配对。旧浏览器不请求此特性，新 Host 不向它发送新帧。旧 Shell 不声明此特性时保留握手时的静态间隔，不视为动态功耗验收通过。旧 Host 可能拒绝新扩展的 connect，扩展保持关闭，不对授权拒绝静默重试。请先完成 Host 升级再明确启用；暂不能升级时停用该扩展，或恢复对应版本的扩展与 Host 后重新确认配对。不要手动扩大授权。

## 3. 浏览器事件示例

以下为 MV3 后台模块的接线示例，需由拟议 shared 实现导入项。空闲态不自设 interval，回调只把 ID 交给同一个调度器。保持顶层注册，权限撤销后回调先退出。不要把该片段当作可安装包。

```js
import {enabled, onHint, forget, reportReason} from '../shared/runtime.js';

function hint(id, reason) {
    if (!Number.isSafeInteger(id) || id < 0) return;
    enabled('downloads.read')
        .then(ok => ok && onHint(id, reason))
        .catch(() => reportReason('UNAVAILABLE'));
}
chrome.downloads.onCreated.addListener(item => {
    if (!item.incognito) hint(item.id, 'created');
});
chrome.downloads.onChanged.addListener(delta => {
    if (delta.state || delta.paused || delta.error || delta.canResume ||
        delta.totalBytes || delta.filename || delta.danger)
        hint(delta.id, 'changed');
});
chrome.downloads.onErased.addListener(id => forget(id));

export async function sampleOne(id) {
    const [item] = await chrome.downloads.search({id});
    if (!item || item.incognito) return null;
    const done = Number.isSafeInteger(item.bytesReceived) &&
        item.bytesReceived >= 0 ? item.bytesReceived : null;
    const total = Number.isSafeInteger(item.totalBytes) &&
        item.totalBytes > 0 && (done === null || done <= item.totalBytes)
        ? item.totalBytes : null;
    return {id, done, total, state: item.state, paused: !!item.paused,
        canResume: !!item.canResume};
}
```

onHint 必须在异步返回时再次核对开关、profileRef、任务代次与 incognito。对未知 onChanged 先核实在途身份，避免用户打开历史下载或整理记录时误发提醒。可信终态可从已登记任务或本次 onCreated 的超短任务进入，孤立历史终态不接入。示例只展示取数，危险性、错误和资源授权需在同一次读取中提取有限字段，不能为每个字段重复查询。

## 4. 数据口径

| 源端条件 | 展示 | 操作 |
|---|---|---|
| in_progress 且未暂停 | 已收、总量可用时的百分比、有效速率及 ETA | 操作请回浏览器，不提供下载控制 |
| paused=true | 已暂停，冻结已收数，无速率和 ETA | 是否继续由用户在浏览器内决定 |
| interrupted 且 USER_CANCELED 等已验证用户取消码 | 已取消，终态 | 不再继续，不自动清除本地文件 |
| interrupted 且 canResume | 中断、可恢复，显示经映射的错误 | 续传需重新核实，不能自动重试下载 |
| 其他不可恢复中断 | 失败，去重提醒一次 | 返回浏览器处理，不暴露原始错误详情 |
| complete | 已完成，即使 total 未知也只显示完成和可信大小 | 只读提示，不提供新的完成文件入口或中转交接 |
| danger 未知、正在扫描、风险未决 | 等待浏览器处理 | 禁止接受风险、自动打开或自动中转 |
| 只有目录事件 | 已写入、估算写入速度、总量未知，最终普通文件按本地检测标识 | 不提供下载控制，不打开临时文件 |

- 文件名取当前 DownloadItem.filename 的 basename，须有敏感展示授权。未确定、未确认临时名或重命名中用“浏览器下载”。不泄漏父目录。真实文件名、显示脱敏与文件操作是三件事。
- 比例仅由同一 DownloadItem 同一回次的 bytesReceived 和 totalBytes 计算。total≤0、负值、越界、空值、非安全整数、done>total 都返回 null。未知传入现有视图时移除 progress。已收等于总量且仍未完成，显示“正在处理”。禁止提前完成提示。fileSize、目录长度、预分配大小不能补 total。
- 单调时钟取增量，首样本不报速度。示例相隔 2 s，从 4 MiB 到 6 MiB，总量 10 MiB，对应 60%、估算 1 MiB/s、剩余约 4 s。可对有效相邻样本采用权重 0.3 的指数平滑，回退、暂停、跨度超过 max(10 s, 2Δ)、任务重建、总量修订时重置。连续两窗零增长清除旧 ETA。它表示已收字节变化率，不能标为实测网络带宽。
- 优先使用有效且未来的 estimatedEndTime，标“浏览器预计”。否则在总量、速率有效时按剩余字节除速率推算并标“估算”。不确定就留空。时间存毫秒，速率为 B/s，展示用 KiB/MiB。
- 单个调度器、每轮至多一次在途查询批。1–4 项按 ID 有界查询，更高并发只在授权范围内批量查 in_progress 并与登记表取交集，最多 32 项，未返回的项不能判完成。并发超限展示汇总和省略数。单项动作先校验 ID、开始标识、profile、generation 和权限。超时结果未知，等待状态确认。

## 5. 跨来源仲裁

强关联只用于展示去重。浏览器和目录没有共同的标准下载 ID。禁止把路径推断当成控制依据。

1. 浏览器主键为已配对主体、profileRef、下载 ID 和开始标识。开始标识建议用下载项的 startTime 经严格解析后的 Unix 毫秒，编码进 activityId，如 `d.47.1797379200000`。缺失时仅用本次会话的随机标识，拒绝跨重连恢复控制。文件主键为本地观察条目与 rename 链。首次绑定生成独立 viewId，既有卡优先沿用原内部 ID。视图与执行句柄分表。
2. 授予 `downloads.match` 后，仅对可确认映射到宿主 XDG 下载目录的本地路径做会话内关联。Host 和 Shell 以短期共享派生密钥计算完整规范路径的 HMAC，精确区分大小写和字节，禁止按 basename、近似时间或大小直接绑定。目录同层、临时到目标完整路径链唯一（目标路径与实际 rename 目标一致，或有明确的临时路径绑定）、时间窗重合且无第二候选才强合并。两端路径表示不一致、沙箱映射未知、同名冲突则降级。标记不写盘，密钥轮换即失效。
3. 目录先到时沿用 500 ms 合并，可将首条弱证据提示最多暂缓至首次事件后 1 s。已关联时目录条目保留影子状态，去掉第二张卡和 toast，浏览器提供真实进度和终态。目录在浏览器之前 rename 也不能抢发成功。浏览器先到时后续强匹配只补文件验证。
4. 无强证据时，同目录、同时间且可能重复的临时文件收进一条“其他文件变化”折叠摘要，不猜配对、不露控制、不连续弹出。同名独立浏览器任务保持分离。无关目录和未桥接软件继续走文件模式。若用户拒绝关联且两个来源同时启用，明确提示可能有独立文件提示，提供只收浏览器下载的可选过滤。禁止为去重全局关掉原监控。
5. 端口失效首先撤销控制。强匹配且原监控仍开时保留 viewId，转回最近文件观察，清百分比、浏览器速度和 ETA。无观察则短示“连接中断”后过期。重新握手按同一任务完整快照接管，不再弹开始。浏览器明确取消/失败后，迟到 rename 不可变成功。
6. 每个已关联 generation 维护一次开始和一次终态。本次不设置自动中转标记。终态记录最多 128 条、120 s，普通展示 12 s。超窗或失去证据不重新执行任何动作。系统原生下载通知没有共同标识时保留原动作，避免再通过 Notify 复制一遍。

**实现绑定**　register 响应协商可选 feature `match-v1`。仅下载 snapshot 或 end 可额外携带 `matchTag`（64 位小写十六进制字符或 null）。`Kmatch = HMAC-SHA256(K, "LB1-match|" + sessionId)` 取原始 32 字节。tag 为该密钥对精确本地绝对路径 UTF-8 字节的 HMAC 十六进制。Shell 对已监控目录的有限候选按当前会话计算，至多 4 个来源。无授权或候选过多直接降级。不要将 tag 当作匿名长期标识。

## 6. 反向控制和文件交接（历史设计，本次排除）

- 点击后向本 session 唯一 owner 定向发送 action，Host 通过当前 port 转发，扩展对原始 ID 做一次 search 校验，再调用 pause / resume / cancel / show。浏览器接口接受后继续读真实状态。禁止点击直接调用 removeFile、erase 或 acceptDanger。收到终态、权限收紧或旧代次即拒绝。
- show(id) 是在文件管理器定位。打开下载列表只在该浏览器支持且经测试时提供，经扩展内固定的本机路由或浏览器自己的 UI，禁止任意 URL。无精确任务 API 时标签写“下载列表”。没有端口时不能假设还可导航到指定下载。
- 默认不申请 downloads.open。断开前用户已授予本地访问且文件通过 [资源交接](SYSTEM_INTEGRATION.md) 校验，可用短时本地引用直接定位文件。打开需真实点击和安全类型检查。无法建立可信引用时引导用户在浏览器内打开。自动加入仅按完成事件、授权根和一次性转交策略，不触发打开或执行。

## 7. 安装兼容矩阵

| 组合 | 安装与验证方法 | 当前承诺 |
|---|---|---|
| Chrome Linux 原生 DEB | 默认用户清单 `~/.config/google-chrome/NativeMessagingHosts/io.github.lbg2002.liquid_bridge.json`，校验真实渠道 ID、绝对可执行路径与握手 | 首发候选，真机 blocked |
| Chromium 原生构建 | 默认 `~/.config/chromium/NativeMessagingHosts/`，确认实际可执行文件和发行渠道，DEB 启动器可能指向其他封装 | 首发候选，独立验证 |
| Chromium Snap / Firefox Snap | 分别核对随包支持、宿主组件、已有 portal、用户确认、拒绝与撤销。检查最终文件是否在宿主可见 | 待实验，不按 DEB 结果宣告支持 |
| Firefox 原生 | `~/.mozilla/native-messaging-hosts/`，allowed_extensions 固定 Gecko ID，验证 manifest 路径与启动参数，使用事件后台 | 需适配，独立权限测试 |
| Edge Linux | 按实际渠道核对 host 目录与应用商店扩展 ID。不得直接套用 Chrome allowlist | 待实验 |
| 各 Flatpak 包 | 记录 app ID、版本、运行时、已有授权与官方支持路径。仅在受支持通道执行自检 | 无官方可用通道时仅文件模式，不安装任意代理或扩大沙箱权限 |
| 未知默认浏览器 | 解析实际 handler，匹配已验证安装或保留原功能 | 不承诺下载遥测 |

管理器安装向导展示将写入的清单、来源 ID、权限、路径与回滚计划。Chrome 清单示意如下，构建时必须替换占位符，拒绝未替换的模板。Firefox 换成 allowed_extensions 数组，只列真实发布 ID。按 Mozilla 的启动约定，Host 核对清单路径和发起扩展 ID。Chrome Linux 取首个参数中的扩展 origin。不得将一种渠道的参数规则套给另一种。需用户在浏览器中完成扩展安装和权限确认。

```json
{
  "name": "io.github.lbg2002.liquid_bridge",
  "description": "Liquid Bridge local downloads",
  "path": "/ABSOLUTE/VERIFIED/liquid-bridge-host",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://REPLACE_WITH_VERIFIED_EXTENSION_ID/"]
}
```

每个组合执行“组件校验 → 浏览器主动一次性 ping → 单个已知/未知长度下载 → 暂停与重连 → 并发及另存为 → 拒权或退出 → 资源归零 → 清单卸载”。必须记录实际包名、发布 ID、版本、端口数、退出耗时和结果。仅在终端启动 Host 不能代替浏览器来源验证。

## 8. 媒体与页面

优先复用 MPRIS。浏览器只暴露一个播放器时只展示一个。用户从扩展按钮分享当前页后，可短时绑定当前窗口和 tabId，复核同一文档及授权，再由浏览器激活该标签。来源变化、隐身、标签关闭、重启或通道过期立即撤回。图标缺失用本地应用图标，不向网站补请求。页面分享租期上限 15 s，禁止为返回标签保持永久连接。

临时收藏和加入中转需第二次明确操作。只允许用户在预览中确认的 http/https 链接，默认移除凭证、查询和片段。带凭证、敏感令牌或无法判断安全性时不提交。存入前说明 Hub 可能持久化，临时分享绝不自动变成持久记录。无授权时连网页标题也不通过分享模块读取。

## 9. LB-13 实施候选（2026-12-16）
Edge Stable 用户清单与 Firefox 固定 Gecko ID/双启动参数分别接入，构建命令 `python3 integrations/browser/build_browser.py firefox /absolute/new-directory`（亦支持 chrome/chromium/edge）。Firefox 候选非签名商店包，需开发测试加载，实际 API 与后台行为待真机。依据 [Microsoft Native Messaging](https://learn.microsoft.com/en-us/microsoft-edge/extensions/developer-guide/native-messaging) 与 [MDN Native Messaging](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging)。桌面入口只作包型提示，原生候选不等于验证。Snap/Flatpak 不写代理或权限，保留目录模式。LB-11/12 已按用户要求排除，不新增控制与交接。

## 10. LB-14 独立主动网页分享（候选）

1. 在原生 Chrome 的扩展管理页面开启开发者模式，单独加载本仓库 `integrations/browser/share`（不是下载扩展目录）。核对其真实扩展 ID。
2. 在灵动岛管理器的应用联动页面启用 `Chrome 网页分享`，开启其独立预览显示开关，原生组件菜单选择安装，输入上述 ID 并确认原生安装渠道。仅写用户级 `io.github.lbg2002.liquid_page.json` 与自有 Host，不改下载 Host。
3. 管理器生成配对码，在分享扩展弹窗中输入并点击配对，按浏览器提示允许 nativeMessaging。授权仅 `pages.preview`，有效期八小时。无下载权限、无访问网页历史权限。
4. 在普通 HTTP(S) 网页点击扩展按钮，再点击读取预览、分享至灵动岛。仅标题和 origin 发往本机，最长15秒；关闭弹窗、导航、切页、撤权或到期清除。当前不支持精确返回标签、收藏或中转。浏览器本地保存配对 token，不保存页面内容。
5. 管理器可单独检查、撤权、卸载。升级后若源码校验变化且原 Host/manifest 完好，使用显式修复并重新配对；若自有文件被修改或路径变化，修复拒绝，需核对原组件再处理。不可强制覆盖第三方文件。

此为候选功能操作说明，未经过真实 Chrome/GNOME 50 测试。新增功能默认关闭，非正式 Release。
