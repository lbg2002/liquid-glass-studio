# 通信、状态与第三方接入契约

## 1. 现有稳定入口

以 [DbusActivityProvider 的内嵌 XML](../../extension/island/providers/dbusActivityProvider.js) 为准。会话总线名 `io.github.lbg2002.LiquidShell`，路径 `/io/github/lbg2002/LiquidShell/Island`，接口 `io.github.lbg2002.LiquidShell.Island`。先用 `NO_AUTO_START` 调 `GetApiInfo`，运行时 API 为 1.3。以下为 D-Bus 参数类型，s 为字符串，b 为布尔。

| 已有调用 | 返回 | 使用边界 |
|---|---|---|
| GetApiInfo() | s | 解析 capabilities，不能只看版本 |
| UpsertActivity(ss)、ClearActivity(s) | b | appId 为旧记录键。短命展示需显式 TTL，保护精确激活 sender，保留 agent: |
| ListActivities()、SendTestActivity() | s、b | 旧列表和演示。不可当作受信任任务发现 |
| AgentActivity(s)、AgentWait(s) | s | 既有托管协议，令牌和结果等待，单次服务端等待最多 20000 ms |

既有 `ActionInvoked(ss)`、`ActivityDismissed(ss)`、`AlertReceived(sssu)`、`AlertDismissed(ss)` 不承载新私有内容。`DirectActivate(ss)`、`ReplySubmitted(ss)` 保留目标连接语义。管理接口另用 `io.github.lbg2002.LiquidGlassStudio` 同名接口和 `/io/github/lbg2002/LiquidGlassStudio` 路径，含 GetRuntimeStatus、AgentRuntime 与配置方法。不要把两个总线对象混用。

## 2. 增量扩展草案，当前不可调用

在原 Island XML 上增加两个方法与一个定向信号，不申请新总线名。实现对应异步入口，运行时开关关闭返回 DISABLED。`GetApiInfo` 仅在可用时追加 `app-bridge-v1`，兼容现有 apiVersion 及所有旧能力。禁用后不建立新的 Bridge 会话。新类型须通过协商，旧端能力缺失仅允许原有限展示，禁止改用老接口尝试执行被拒操作。

| 名称 | 签名 | 语义 |
|---|---|---|
| BridgeRequest | (s) → (s) | 单条 UTF-8 JSON。普通会话 op 仅 hello、register、snapshot、end、ack、close，管理会话另允许 status。每次从 invocation 读取 sender |
| GetBridgeStatus | () → (s) | 仅返回开关、协议、聚合计数、错误码和状态修订号。管理器的逐应用状态经专用授权会话读取 |
| BridgeEvent | (s) | `Gio.DBus.session.emit_signal(destinationUniqueName, path, iface, ... )`。类型仅 action、policy、revoked、resync、statusChanged。接收端检查真实服务 owner |
| 管理器专用 | BridgeRequest(s) 的 op=status | 需经配对的 manager 与 bridge.inspect，只返回各适配器安装提示、状态、数量、能力、原因和代次。状态变更合并通知，页面退出 close |

发现返回的能力表示协议可用。握手返回的能力为实现能力、应用当前能力、授权、用户偏好与运行策略的交集。无 owner 或超时返回 unavailable。关闭总线 API 后管理页读取本机偏好并显示外部通道已关。

### 建立和关闭

1. 安装或配对由管理器确认，生成本地 profileRef、独立密钥和 grantGeneration，绑定注册表中的 adapterId、appId、允许的安装身份与 scopes。见 [安全设计](SECURITY.md)。首次握手前不给活动内容。
2. `hello` 包含 v、op、requestId、adapterId、profileRef、clientNonce。服务端按真实连接限速，返回 serverNonce、challengeId、clientOwner、serverOwner、grantGeneration、serverProof、expiresInMs=5000。客户端检查两个 owner、本地策略和证明。
3. `register` 包含 v、op、requestId、challengeId、clientProof 和 requestedScopes。一次性挑战绑定上述连接。成功返回随机 sessionId、epoch、可用 scopes、minIntervalMs、maxActive、maxFrameBytes。服务只接受同一个唯一连接。没有通过双向确认不得发送用户数据。
4. 每个任务首次 snapshot 的 generation 从 1 起。首次响应带服务端 taskRef。对同一活动的下一次快照继续使用相同 generation 和严格递增 seq。确认相同请求不重复副作用。普通任务终态用 end，断开用 close。关闭或 owner 消失立即失效，即使卡片为展示保留。
5. 重新连接重新握手，获得新 epoch，仅接受当前有效任务的完整快照。按已配对来源、profileRef、activityId、generation 和可信开始标识恢复旧视图。无法证明连续性时新建记录，不恢复按钮或旧指令。

### 认证后所有请求的公共约束

除 hello 和 register 外，每次请求都要带 v、op、requestId、sessionId、epoch。close 仅需这些字段，status 不带搜索条件或任意目标。close 返回后注销会话。请求去重在授权检查之后进行，同一 requestId 对应不同内容返回 CONFLICT。重复请求只能返回当前权限下可见的最小结果。重复的 ack 含相同 actionNonce 时不能第二次产生资源交付。

当前适配器仅通过已协商 feature 增加字段。下载会话可协商 interval-v1，复用定向 BridgeEvent 推送有效策略变化；不得增加心跳、采样源或权限。协商、字段与混用版本限制见 [浏览器联动](BROWSER_BRIDGE.md)。下载的 match-v1 仅允许 snapshot 和 end 中的 matchTag，具体计算见 [浏览器关联](BROWSER_BRIDGE.md)。resource-v1 仅允许已发出资源意图的 ack 中携带 resources，详见 [本地交接](SYSTEM_INTEGRATION.md)。未声明 feature 时多余字段必须被拒绝。握手的 requestedScopes 之外可按版本协商字段 features，双方先取交集。服务端绝不直接执行客户端传来的动作。

### 数据示例

以下是完成握手后的**草案**请求。示例使用短占位 ID，生产时随机 sessionId、taskRef、requestId、actionNonce 为 128 bit 小写十六进制，nonce/challenge 规则见安全文档。同步普通进度时只发送最新完整状态，清空字段用 null，不沿用上次百分比。

```json
{
  "v": 1,
  "op": "snapshot",
  "requestId": "9e87bdfa1301c4dd9ccc2a93adbcaded",
  "sessionId": "bac84c424313d003f8cf87bbe1b37508",
  "epoch": 3,
  "adapterId": "browser.chrome",
  "appId": "google-chrome.desktop",
  "activityId": "d.47.1797379200000",
  "generation": 1,
  "seq": 17,
  "occurredAtMs": 1797379215000,
  "type": "download",
  "state": "running",
  "title": "浏览器下载",
  "progress": {
    "unit": "bytes",
    "done": 5242880,
    "total": 20971520,
    "ratePerSec": 349525,
    "rateSource": "sample",
    "etaMs": 45000,
    "etaSource": "derived"
  },
  "actions": ["pause", "cancel"],
  "window": null,
  "resourceRef": null,
  "error": null,
  "ttlMs": 30000
}
```

| 字段 | 约束与含义 |
|---|---|
| v、op、requestId | v 严格等于 1，未知版本拒绝。新请求用新 ID，原样重试保留 ID |
| appId、adapterId、profileRef | 依登记绑定，不能覆盖真实身份。profileRef 从会话推导，不使用浏览器配置目录或账号 |
| activityId | 1–96 ASCII，`^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$`。仅来源内唯一，禁止路径及保留前缀。主键含配对主体、profileRef、activityId、generation |
| epoch、generation、seq | 正安全整数。epoch 由服务分配，会话重建改变。generation 区分同 ID 的不同任务，seq 在同代递增。服务单调接收时间管 TTL，occurredAtMs 仅展示 |
| type、state | download、transfer、job、document、calendar、system、page 使用各适配器允许的子集。媒体仍走 MPRIS，交互仍走 Agent。状态见下表 |
| title、error | 最多 120 个 Unicode 标量，拒绝控制字符和双向覆盖符。error 只接受枚举 code 与 retryable 布尔。业务错误枚举为 NETWORK、IO、NO_SPACE、ACCESS、INTERRUPTED、SOURCE、UNKNOWN。标题不解释为标记，禁止原始异常、URL 或脚本 |
| progress | 可为 null。unit 仅 bytes、items、steps。done 为非负安全整数或 null，total 只接受正安全整数或 null。仅同单位、已知且 0≤done≤total 时产生比例。无效源端值先归一为 null。未结束即便字节相等也不写“完成” |
| 速率、ETA | 数值有限且非负或 null，rateSource 为 sample、reported 或 null，etaSource 为 browser、derived、reported 或 null。无数值则来源也为空。暂停、回退、失效清空估计 |
| actions | 去重后最多 3 项。取 pause、resume、cancel、open、reveal、openDownloads、transfer、activate、restore 中获准的子集。标签和图标由桌面本地映射 |
| window、resourceRef | 可空。窗口只接受与原 v1 兼容的 version、actionId、windowPath，真实连接必须是窗口所有者。resourceRef 是本会话不透明引用，禁止任意命令、路径、URL 或 PID |
| ttlMs | 1000–120000。持续变更快照刷新租期。活跃但无变化可合并至租期过半时续一次，不能为已暂停、已结束或无任务状态发心跳 |

### 任务状态机

| 当前 | 接收 | 结果 |
|---|---|---|
| 无 | queued、running、paused、interrupted 或可信直接终态 | 分配一次视图，秒完成只提醒终态 |
| queued / running | running、paused、interrupted | 合并进度。中断只在明确可恢复时保留，移除过时控制 |
| paused / interrupted | running 或新的可信快照 | 清空速率基线，按源端确认恢复。无法续传的中断用 failed |
| 任意非终态 | end + completed、failed、cancelled | 清普通队列、进入短暂展示、去重终态。最高保留 12 s 可见，墓碑 120 s |
| 已终态 | 同代迟到的 snapshot/end | 同请求回原结果，其他返回 STALE，不复活 |
| 断开、撤销、过期 | 本地 unavailable | 撤销执行权，撤销时清内容。不能据断开推断取消或成功 |

`end` 与 snapshot 同形，state 必须终态，清进度控制。失败要有规范化错误。新连接不得仅凭自报 generation 抢占另一在线连接。简短 ACK 示例为 `{"ok":true,"seq":17,"accepted":true}`，首个 snapshot 另带 taskRef。拒绝示例为 `{"ok":false,"error":{"code":"RATE_LIMIT","retryAfterMs":1000}}`。结果指本层接收，业务成功需独立终态。

### 用户动作

```json
{
  "v": 1,
  "type": "action",
  "sessionId": "bac84c424313d003f8cf87bbe1b37508",
  "epoch": 3,
  "taskRef": "32b15edcbafe44272ad3c453032a34ca",
  "generation": 1,
  "actionNonce": "790df24da9cc45309a1e2a9ad0433945",
  "verb": "pause",
  "expiresInMs": 3000
}
```

点击时检查当前 taskRef、代次、owner、权限、状态和动词，取消需二次确认。每任务至多一个在途动作。归属端重新查询目标并核对开始标识，只有本会话登记任务可执行。`ack` 携带 v、op、requestId、sessionId、epoch、taskRef、generation、actionNonce、outcome（accepted / rejected / unknown）和可空 error。超时显示“结果待确认”，不自动重发。以随后状态为准。已处理动作 nonce 不再执行。BridgeRequest 不提供主动调用 action 的操作。

`policy` 仅传策略代次和最小更新间隔，`resync` 请求一次当前任务快照，`revoked` 后关闭连接，`statusChanged` 只传修订号。文件的受限提交见 [系统联动](SYSTEM_INTEGRATION.md)，不能由任意 snapshot 内嵌文件指令。

| 代码 | 客户端处理 |
|---|---|
| DISABLED、UNSUPPORTED、VERSION | 停止该能力并展示原路径。不得绕过禁用 |
| INVALID、TOO_LARGE、FORBIDDEN、REVOKED、OWNER_GONE | 丢弃。身份或授权失效时清会话和缓存，等待用户或新 owner |
| STALE、CONFLICT、NOT_FOUND | 停止旧任务控制，仅在必要时单次重取状态 |
| RATE_LIMIT、LIMIT、BUSY | 按 retryAfterMs 和资源上限合并，禁止积累无限重试 |
| TIMEOUT、UNAVAILABLE、INTERNAL | 释放过期资源，按适配器降级。动作不自动重放 |

## 3. 现有第三方接入示例

### CLI 和 Python SDK

先在真实用户会话按 [本地集成说明](../LOCAL-INTEGRATION.md) 安装。以下 CLI 从仓库根执行，第一条只读。第二条在用户主动运行时发一条无敏感内容的短通知。授权命令只由所有者执行，示例 profile 使用独立新名称，不覆盖既有授权。

```bash
/usr/bin/python3 bin/liquid-ctl capabilities --json
/usr/bin/python3 bin/liquid-ctl notify --app experiment --title '验证完成' --ttl 8 --json
/usr/bin/python3 bin/liquid-agent grant experiment --scope display --hours 1
```

运行环境用 `PYTHONPATH=sdk /usr/bin/python3`。本例模拟两次业务回调，sleep 仅用于离线示例满足现有写间隔。实际由训练循环的阶段回调驱动，禁止另起常驻线程。

```python
import time
from liquid_island import AgentSession, IslandError, PolicyError

try:
    with AgentSession("experiment") as session:
        handle = session.activity("训练验证", progress=0, ttl=60)["handle"]
        time.sleep(1)
        session.update(handle, progress=0.5, subtitle="第 1 / 2 轮", ttl=60)
        time.sleep(1)
        session.finish(handle, "验证完成")
except (IslandError, PolicyError):
    print("灵动岛不可用，实验继续")
```

完成后可由所有者执行 `/usr/bin/python3 bin/liquid-agent revoke experiment`。现有 finish 会填满进度条，不用于失败或取消。失败场景清理旧卡并在限速允许时以独立状态提醒，或采用新协议 failed。AgentSession 不提供跨进程通用任务取消。

### GJS 异步展示

独立 GJS 应用在已有主循环里调用。仅发送可公开的旧状态，不携带可控资源。该调用返回 true 不代表应用拥有新能力。

```js
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

export function reportSaved() {
    const name = 'io.github.lbg2002.LiquidShell';
    Gio.DBus.session.call(name, '/io/github/lbg2002/LiquidShell/Island',
        name + '.Island', 'UpsertActivity',
        new GLib.Variant('(ss)', ['example-editor-status',
            JSON.stringify({kind: 'status', title: '文档已保存', ttlMs: 6000})]),
        new GLib.VariantType('(b)'), Gio.DBusCallFlags.NO_AUTO_START,
        1000, null, (bus, result) => {
            try {
                const [ok] = bus.call_finish(result).deepUnpack();
                if (!ok) console.warn('展示请求被拒绝');
            } catch { console.warn('灵动岛不可用'); }
        });
}
```

要做双向控制，先完成 LB-04 和 LB-19，再使用同一长连接会话。第三方提交能力表、数据字段、用户撤销入口和故障降级用例，先在隔离总线校验，后在真实桌面启用。浏览器接入示例见 [BROWSER_BRIDGE](BROWSER_BRIDGE.md)。诊断步骤见 [ACCEPTANCE](ACCEPTANCE.md)。
