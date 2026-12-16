# 适配器开发规范

## 注册表与装载

注册表保留 manifest 数据，不运行探测。示例为拟议内建描述。`factoryKey` 只查静态白名单。外部应用永远只交换数据。

```json
{
  "id": "browser.chrome",
  "kind": "external",
  "factoryKey": "browserDownloads",
  "desktopIds": ["google-chrome.desktop"],
  "requires": ["island-api", "webextension", "native-host"],
  "scopes": ["downloads.read", "downloads.control", "files.reveal"],
  "defaultEnabled": false,
  "supports": ["snapshot", "end", "ack"]
}
```

Chrome 渠道别名与路径由安装清单验证。默认浏览器只是通过 Gio 默认 HTTP/HTTPS handler 解析的偏好，解析到已有适配器后共享实例。未识别软件显示“仅系统通知”。只有开启功能或管理器手动测试才检查依赖。缺应用时不加载工厂，复用现有 AppCatalog 的变动或下一次用户操作重查。

| 适配器 | 资源唯一所有者 | 条件与释放 |
|---|---|---|
| 原生媒体 / 通知 | MprisProvider / NotificationProvider | 原设置有效时借用。新功能关闭只撤销附加过滤和控制 |
| 下载目录 / 被动日历 | WorkflowProvider 各自 feature scope | 继续维护单一 monitor 或订阅。Bridge 关闭归还原展示出口 |
| 浏览器下载、主动分享页 | 每浏览器配置的扩展 + 一条短期 Host 通道 | 按 profileRef 分区，在下载与网页两项均无租约时释放，页面不能借用下载授权 |
| Hub | DropHubCoordinator 与原 GTK 进程 | 仅已开启、存活、完成协议协商时可交付。Broker 不持有第二个 HubStore |
| EDS / 菜单 | 授权日历视图或一次性操作 / 用户调用的菜单 | 缺依赖安全退出。无第三方轮询代理 |
| 本地任务 | 原 SDK、受信合作程序、MCP 客户端 | 由程序主动发起，应用退出即释放执行权。旧托管卡沿用 TTL |

## 内部接口草案

```ts
interface Adapter {
  describe(): Descriptor
  probe(ctx: ProbeContext): Promise<ProbeResult>
  start(ctx: AdapterContext): Promise<void>
  configure(delta: PolicyDelta): void
  dispatch(request: BoundAction): Promise<Ack>
  stop(reason: StopReason): void
  destroy(): void
}
```

- describe 只读、无 I/O。probe 只查明确依赖或发一次用户请求的握手，返回 installed、available、missing、reason 和 checkedAt。禁止探测即唤醒应用。
- ctx 含 scope、epoch、clock、publish、finish、invalidate、policy、reportHealth。只暴露受限回调，禁止传整个 Controller、任意执行器或视图对象。异步 start 只能为当前代发布。成功后按来源区分等待连接与已握手。
- configure 在有效设置真正改变时调用。收紧权限先令旧动作失效，缩减采样预算立即向上游下发。dispatch 接收已经绑定的内部对象，仍要复查归属和取消状态。禁止由网络、网页或原始消息直接调用。
- stop 同步切断入口并取消子作用域。返回后晚到回调不能触及视图。destroy 可重复，释放所有引用，异步收尾有界且不阻塞 Shell。单测用可控时钟、模拟 owner 和可计数的 scope。

## 生命周期

| 原状态与事件 | 新状态 | 必做动作 |
|---|---|---|
| 注册、默认关闭 | disabled | 零构造、零适配器监听、零 I/O |
| 打开但缺应用、依赖或权限 | missing / denied | 只留原因，停止探测。安装、授权或手动测试才重新评估 |
| 条件满足 | initializing → ready | 创建新 scope 和 epoch，连接已有信号一次。外部无端口显示待命 |
| 外部应用主动请求 | connecting → connected | 5 s 内完成认证，失败销毁挑战。原生订阅只报告 subscribed |
| 首条有效任务 | active | 登记 owner、任务、预算和结束条件 |
| 最后一项结束 | draining → ready | 停采样、发送必要尾帧、撤销动作，端口与 Host 释放 |
| 服务退出、端口丢失 | degraded | 标记无控制，按可用来源回退，立即销毁连接子 scope |
| 可恢复临时错误且任务仍活跃 | reconnecting | 本次故障最多 3 次，1、2、4 s 加 0–20% 抖动，成功快照后清计数。连续抖动 60 s 最多 3 次，超过等新外部事件或手动重试 |
| 权限拒绝、版本错误、缺包、明确关闭 | denied / unsupported / disabled | 不重连。去掉定时器、回调、所有者引用、挂起动作和敏感记录 |
| 禁用扩展、注销、销毁 | destroyed | 逆序清理，重新 enable 创建全新实例 |

休眠前和锁屏后暂停活动采样、清待处理点击、取消重连和配对，主动要求外部关端口。恢复以新代、一次状态快照或下一次真实源端事件为准。不能指望已关闭的浏览器 Host 被 Shell 反向拉起。页面刷新、设置首次构建、焦点变化均不得重置故障次数。

## 复用 ProviderScope 的注意事项

给每个实例、连接分别持有作用域。连接更换时销毁旧实例并移除其清理引用，避免长期向父级 defer 栈追加闭包。`scope.timer(key,...)` 会替换同键定时器，连续进度调用必须先检查 pending。`defer` 只注册一次清理，异步返回时若 scope 已关闭，直接释放刚拿到的资源。

```js
async function refreshOnce(adapter, query) {
    const ticket = adapter.epoch;
    const scope = adapter.scope;
    const result = await query(scope.cancellable);
    if (!scope.active || adapter.scope !== scope || adapter.epoch !== ticket) {
        result.dispose?.();
        return;
    }
    adapter.accept(result);
}
```

把 connect、总线订阅、Gio.bus_watch_name、文件监控、异步进程、I/O、单次 source、Clone、动画回调、未完成回复和待执行指令纳入资源计数。单个 start 抛错即局部 stop，不阻断其他 provider。运行时状态只上报原因码、代次、计数与脱敏时间。测试须覆盖重复 configure、旧异步回调、关闭后首次事件、二次 destroy、停用期间完成握手、服务 owner 更替和连续失败。
