# 低功耗预算、对照实验与测量方法

## 验收口径

以下是新增成本上限。**尚未取得 Ubuntu 26.04 / GNOME 50 的测量结果。** 每份报告同时列出原始绝对值、同配置增量、噪声和异常，两组都保留原中转站、天气、工具、MPRIS、智能体和玻璃设置。

| 指标 | 目标与口径 | 失败处置 |
|---|---|---|
| 长期空闲进程 | 新增 0。包括 Host、临时辅助、被联动额外拉起并长期存在的系统服务、额外驻留浏览器进程 | 找出持有端口或自动激活点，取消自动启动 |
| 空闲周期轮询 | 新增 0 次。无任务时无采样、重试、心跳、状态刷新 interval | 追踪 source 创建和销毁栈，改由事件驱动 |
| 平均空闲 CPU | 配对差≤单核 0.1 个百分点，包含可归因的 Shell、浏览器及其子进程、Host、Hub 和相关服务 | 先降低事件订阅范围，再检查重复渲染和后台唤醒 |
| 空闲内存 | 新增总 PSS≤10,000,000 字节，另列各进程 RSS、PSS、峰值和变化趋势 | 去掉预加载、缓存和后台组件，不以共享页重复加总或只报 Host |
| 空闲网络 | 额外请求 0 次，含封面、图标、遥测、云日历同步和组件检查 | 停用对应路径。天气等原有网络单列，出现无法归因差值记未判定 |
| 禁用残留 | 新增子进程、定时器、监听、未完成动作、总线对象、动画和文件监控 0 个 | 禁用动作当下拒绝输入，进程异步退出。2 s 检查，10 s 再查，异常保留证据 |
| 响应与稳定性 | 建议普通进度 P95≤当前间隔+150 ms，终态和点击本地反馈 P95≤150 ms，新增单次 Shell 回调 P95≤2 ms。任何因新增路径造成的冻结均失败 | 先标失败或测量不足，移出主线程、限批和缩小可见区，不放宽门槛掩盖问题 |

单次的未来提醒和过期清理要有真实对象及截止时间，单列唤醒次数。没有对象时一个也不保留。原版待机动画及已有功能不归零，必须比较是否因新增路径被额外唤醒。

## 调度表

由 extension.js 复用 PowerMonitor.state 和 resolveEffectivePowerMode 传有效策略，不再订阅第二套电源信号。在 `onBattery`、`powerProfile` 尚不可信时采用电池档，不能依赖默认 onBattery=false。系统限制、用户全局和单应用限制取最慢档。供电变化立即调整下一次截止，不补发积压帧。

| 条件，按优先级 | 普通进度最短间隔 Δ | 动效 |
|---|---|---|
| 关闭、锁屏、休眠 | 完全停止新增采样 | 销毁额外效果 |
| 没有可运行任务 | 无周期调度 | 无新增空闲动效 |
| power-saver、eco-css、paused、低电量或用户极省 | 5000 ms | 不增加动画 |
| 电池或电源状态未确认 | 2000 ms | 简化为淡入，至多 140 ms |
| 插电且明确 performance 并允许高频 | 500 ms | 沿用用户设置 |
| 其他已确认供电 | 1000 ms | 默认效果 |

Δ 同时约束上游采样、Host 普通批次和下游渲染。不是每一层都再等待一次 Δ。源端批次可立即进入本窗尚未刷新的输出。已有 MPRIS 在可见时本地推算，浏览器下载不加入其每秒计时器。旧目录 500 ms 的观察机制单独保留，接管后避免重复查询被遮蔽的文件。

## 高频事件与内存

- 同一代每任务只存最新普通值。按适配器或档位设一次截止，未设置才排 source，连续事件只替换值。以 `max(now,lastFlush+Δ)` 为目标。按键归并、按批调用一次渲染，回调慢时跳过错过的窗。没有变化不分配 UI、不排序、不写磁盘。结束、失败、明确点击、撤权优先，删除对应普通值，立即反馈但不绕过安全限额。
- 建议上限为 8 个活跃外部会话、每会话 32 个活动、全局 64 个活动、128 条终态记录保留 120 s、128 个请求去重项/会话、16 KiB/帧。桥接缓冲总量先限 1 MiB，每轮处理至多 16 个普通事件或 2 ms，达到任一边界让出主循环。新任务超限拒绝并给出摘要，不挤掉需人处理的确认。每个资源引用均有自己的清理时点。
- 对全速 1000 条/s 的本地生产者，先在调用方合并。Host 不能逐条唤醒 Shell。外部请求限额见 [安全设计](SECURITY.md)。按需保留数字、枚举和短文本，禁止保留原始消息、全量历史和额外封面缓存。按代次检查异步到达，过期回调不得重新创建 source。

## 已执行的进程模型微基准

在此次审查的 Debian 13、x86_64、系统 Python 3.13.5 隔离环境运行。以标准库模拟长度前缀 JSON 的请求/应答。两种模式先各预热 2 条，交替顺序跑 5 轮，每轮 60 条相同结构更新，不插入 sleep。结果取各轮中位数。每轮从建立首个进程计至回收最后进程。子进程 CPU 取 RUSAGE_CHILDREN 用户加系统时间，单进程 RSS 是首次应答后的一点采样。

| 模式 | 每轮启动 | 子进程 CPU ms | 总墙钟 ms | 首条往返 ms | 后续单条往返中位数 ms | 首次 RSS KiB |
|---|---:|---:|---:|---:|---:|---:|
| 每条新进程 | 60 | 904.213 | 921.646 | 12.563 | 12.762 | 6976 |
| 活动期复用 | 1 | 15.218 | 16.526 | 12.726 | 0.028 | 6980 |

五轮子进程 CPU 原始值，单位 ms。单发为 901.411、949.395、904.213、897.124、924.662。复用为 17.716、15.216、14.856、15.218、16.140。单发后续往返含启动，不含退出等待。整轮墙钟含退出。结果支持单次自检用 sendNativeMessage、连续进度用 connectNative。复用期间需要保留进程与浏览器 worker，只有真实活跃时才值得承担。

**边界**　这里只测解释器、管道、JSON 和进程切换。没有 Chromium、浏览器 worker、Gio、真实下载、总线授权、Shell 渲染、电池或功耗读数。环境中仅有损坏的 Chromium 启动包装，真实可执行文件缺失。没有比较 Rust。此表不能用于宣称已达到任一桌面预算。

<details>
<summary>复跑微基准，两个临时脚本放在同一空目录</summary>

以 `host.py` 保存以下代码。

```python
import sys,struct,json
r=sys.stdin.buffer
while True:
    h=r.read(4)
    if not h:break
    n=struct.unpack('=I',h)[0]
    if n>16384:sys.exit(2)
    msg=json.loads(r.read(n))
    a=json.dumps({'ok':True,'seq':msg['seq']},separators=(',',':')).encode()
    sys.stdout.buffer.write(struct.pack('=I',len(a))+a)
    sys.stdout.buffer.flush()
```

以 `bench.py` 保存以下代码，在该目录执行 `/usr/bin/python3 bench.py`。0 表示单发，1 表示复用。输出依次为子进程 CPU、墙钟、首条、后续和首次 RSS。RSS 返回 0 表示未采到，报告中改记 blocked。

```python
import time, resource, statistics as st, subprocess as sp, sys,struct,json
def start():
    return sp.Popen([sys.executable,'-I','-S','host.py'],stdin=sp.PIPE,stdout=sp.PIPE)
def stop(p):
    p.stdin.close(); assert p.wait()==0;p.stdout.close()
def timer():
    r=resource.getrusage(resource.RUSAGE_CHILDREN)
    return 1000*(r.ru_utime+r.ru_stime)
def run(reuse,N=60):
    start_cpu=timer();l=[];t=time.monotonic_ns();rss=None
    for i in range(N):
        msg=json.dumps({'seq':i,'v':1,'id':'synthetic','state':'running','received':i*100,'total':N*100},separators=(',',':')).encode()
        ts=time.monotonic_ns()
        if not i or not reuse:p=start()
        p.stdin.write(struct.pack('=I',len(msg))+msg);p.stdin.flush()
        size=struct.unpack('=I',p.stdout.read(4))[0];assert json.loads(p.stdout.read(size))['seq']==i
        l.append((time.monotonic_ns()-ts)/1e6)
        if i==0:
            try:rss=int(next(a for a in open('/proc/%d/status'%p.pid) if a.startswith('VmRSS:')).split()[1])
            except:pass
        if i==N-1 or not reuse:stop(p)
    return [round(x,4) for x in (timer()-start_cpu,(time.monotonic_ns()-t)/1e6, l[0],st.median(l[1:]),rss or 0)]
print(sys.version,flush=True)
run(False,2);run(True,2)
v={0:[],1:[]}
for i in range(5):
    for reuse in (i%2,1-i%2):
        a=run(reuse);v[reuse].append(a);print(reuse,a,flush=True)
for k in v:print('median',k,list(map(st.median,zip(*v[k]))))
```

</details>

## 实机实验设计

### 对照组和负载

- A 为 v3.2.2。B 为候选代码且新增总开关关闭。C 为新增开关打开、无适配器。D 为每个适配器分别开启。E 为常用组合。F 为全部可用适配器同时启用。分别报 B−A、C−A、D−A、E−A、F−A 及相对 B 的变化。未安装与装上但未启用的扩展也要分别测。不能只选最省电的基准组。
- 固定机器、内核、桌面扩展、分辨率与缩放、亮度、网络、浏览器配置和打开页面。分插电均衡、插电性能、电池、系统省电四档，记录实际生效的 profile、温度、电量和后台同步。先空白对空白估算噪声，再在每档按 A–候选–候选–A 顺序配对，至少 3 组。预热 5 min，空闲每段 15 min，管理器关闭。另测管理页可见及离开，应用退出后再观察 10 min。
- 负载每段至少 10 min。用可控本地测试源分别做已知长度、未知长度、暂停/恢复、断点、取消、失败、秒完成、4 项与 32 项并发。叠加 MPRIS 切歌、通知、1/100/1000 条每秒的训练回调、目录 rename 风暴、日历同步。对比折叠与展开。按预定输入脚本执行，保留实际事件数和合并比。
- Native Messaging 单独比较真实 sendNativeMessage 与同一 Host 实现 connectNative，1/10/60/600 帧、相同 payload 和事件时点，每组 5 轮。测启动次数、worker 唤醒、累计 CPU、峰值/稳态 PSS、首帧与稳态 P95、每任务能量、尾帧后退出时间。禁用 DevTools 干扰。没有真实浏览器时整项 blocked。
- 做至少一次 8 h 混合负载与一次 24 h 稳定性观察。每小时制造、结束同一批任务，并用相同静置窗口比较 PSS 低点、活动表、source、FD、Actor 和子进程。100 次关闭/启用后计数应回到基线。若低点持续上升，给出增长率、时间序列与定位结果，未解释前不判通过。

### 采集与计算

| 指标 | 方法 |
|---|---|
| 进程与 CPU | 记录 PID、启动时间和进程树，读 /proc/PID/stat 的 utime、stime 与 CLK_TCK。单核百分比为 100 × CPU 秒 / 墙钟秒。用任务范围内的 cgroup 计数或进程回收统计补短命进程。禁止与已包含的子进程再次相加 |
| 内存 | /proc/PID/smaps_rollup 取 Pss 与 Rss，KiB 乘 1024。分 Shell、浏览器进程组、Host、Hub、其他被激活服务。浏览器扩展可与其他内容共享进程，配对干净 profile 后比较整个浏览器树，并列可分离的 worker 指标 |
| CPU 唤醒 | 同配置下用可用的 powertop、Sysprof 或调度跟踪，分别报系统唤醒/s、相关线程唤醒/s、深睡驻留率。上下文切换次数或 task-clock 不能替代唤醒 |
| 能量与功率 | 插电优先外部功率计，控制充电状态。电池使用 [UPower Energy / EnergyRate](https://upower.freedesktop.org/docs/Device.html) 或可靠电池计量，Wh 差 ×3600 / 秒得到平均 W。附记录精度。可选 [powercap](https://docs.kernel.org/power/powercap/powercap.html) 的 energy_uj 按 max_energy_range_uj 处理回绕，除以 10⁶ 和秒数得到对应域 W。不得将 CPU 域充当整机，AMD 机器缺该接口时标明 |
| 网络与 UI | 受控网络测试只计请求数量和进程归属，不采 URL/正文。记录源事件、Host 入站、Shell 接受、可见帧与点击反馈。跨时钟先校准或用同一观察器，报告 P50/P95/P99 和掉帧，禁止拿函数返回时间替代可见帧 |

记录样本数、每轮差值、配对均值和离散度。预算边界落在噪声区间时标为 inconclusive，延长样本或增加配对，不能填 0。任何指标缺失写 blocked 和原因。等待硬件时可完成计数、状态和模拟负载，不能给出功耗通过结论。整机功耗和唤醒暂无用户指定的数值阈值，若出现可重复增量须给出归因、降级方案和复测，不默认为通过。
