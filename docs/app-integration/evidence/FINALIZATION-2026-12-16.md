# F1–F4 收尾候选覆盖与验收边界

代码基线：`2e0176b407e0b083c2f102769705ac5022292893`；本次仅汇总此前实际推送、Actions 状态以及未关闭的风险。候选覆盖 17/17 不代表正式验收通过，也不代表所有真实业务适配已完成。

## 本轮实现与 CI 核查

| 审查项 | 实现提交 | Actions | 核查时状态 |
|---|---|---|---|
| R07/R11 | [a8c970b](https://github.com/lbg2002/liquid-glass-studio/commit/a8c970b766d0e8e61d34ce4527a8ea4699938ab7) | [49786713973](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49786713973) | success |
| R10/R09 | [8c147af](https://github.com/lbg2002/liquid-glass-studio/commit/8c147af96230cbe68c300bb1fe339f07f648fe05) | [49786853201](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49786853201) | success |
| R09/R17 | [270801f](https://github.com/lbg2002/liquid-glass-studio/commit/270801f85680cd8dc247610f6753206d857314ab) | [49787027724](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49787027724) | success |
| R14 | [f296f5a](https://github.com/lbg2002/liquid-glass-studio/commit/f296f5abf8baf1cbd96fff81d83045635c6e8454) | [49787109012](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49787109012) | success |
| R05 | [b106e34](https://github.com/lbg2002/liquid-glass-studio/commit/b106e34ca60bae9c6570657d11098a1ef9c108e1) | [49787365625](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49787365625) | success |
| R15 | [a8103fd](https://github.com/lbg2002/liquid-glass-studio/commit/a8103fdcee12726bc64c97a9e94ba380b46eeb7e) | [49787554103](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49787554103) | success |
| R07/R10/R11/R14/R17 复核 | [1978637](https://github.com/lbg2002/liquid-glass-studio/commit/197863702ce51e5060b611f6557f9b8b89073338) | [49787806706](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49787806706) | in_progress |
| R05/R15 复核 | [2e0176b](https://github.com/lbg2002/liquid-glass-studio/commit/2e0176b407e0b083c2f102769705ac5022292893) | [49787996475](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49787996475) | in_progress |

前一轮累计 CI [49785580391](https://github.com/lbg2002/liquid-glass-studio/actions/runs/49785580391) success；上表是当前读取快照，非未来结果。证据按实际 SHA 绑定。未在此环境执行目标 GNOME 桌面或硬件功耗实验。

## 剩余风险及真实验收

| 项目 | 已有候选 | 仍需完成/核查 |
|---|---|---|
| R01–R04/R08/R12/R13/R16 | 文件队列、媒体竞态/封面、安装归属、销毁、授权 watch、helper、发布证据检查 | 真机高频压力、图像解码性能、旧安装与纯扩展包回归；证据真实性仍人工审阅 |
| R05 | 重叠提醒、按源系列替换、有界早期信号、疑似全天抑制、单调去重 | 50.4 上游无全天明确字段；真实 EDS、DST、时区、零实例系列及日历编辑仍需验收/完善 |
| R06 | 主动 heartbeat、短任务清理 | 调用方必须提供既有回调；无回调的长阻塞任务不能保证持续显示；真实训练与 SDK D-Bus 宿主验收 |
| R07 | 未知 ActionGroup 阻断额外激活 | 真实轻笺多窗口及焦点切换；无法确证时保留原动作 |
| R10/R11 | 实际 match 授权清理、单调原生媒体锚点、恢复后 Position 查询 | 真实下载/媒体所有者换主与休眠；旧外部媒体时间协议不改；会话终止可能回退两张独立卡 |
| R14 | 单次消费、并发取消、RPC deadline | IntentOS 真实 Broker 不在此仓库，执行前 digest/generation/风险/账本复核必须由其负责；清理是独立调用，非硬实时 |
| R15 | 锁内复查、/proc、共享/排他运行 lease | 新版合作组件覆盖；旧客户端、导入阶段、不同配置根、GNOME 手动启用仍有窗口；实机断电恢复/升级回滚 blocked |
| R09/R17 | 普通事件合并、HMAC 精确复用、逐项时间预算、电源共享调度、隐私暂停 | 单项不可抢占；P95/CPU/PSS/功耗及真实 PackageKit/多屏/长稳 blocked |

## 真机验收顺序

1. 专用 Ubuntu GNOME 50 Wayland 测试用户，独立检出；保留当前工作会话，禁用新增联动对照 v3.2.2。先做启停、锁屏/休眠、混合显示器、通知首条、窗口与 Hub 回归。
2. 实测应用更新：关闭全部组件及浏览器，禁用扩展，验证活跃/重开竞争、失败回滚、异常中断和 schema 恢复；不可在当前工作会话强制重载或模拟断电。
3. 按 A03/A05/A06 验证真实 Chrome/Chromium/Edge/Firefox 的只读下载、match 选择与撤权，明确各包型，不恢复 LB-11/12。源文件变化可能要求按既有安全修复入口修复 Host 并重新配对，不跳过完整性验证。
4. 本地测试日历、PackageKit、播放器、轻笺及实际 ZCode/Codex/DSH、科研回调与 IntentOS Broker 逐项核对；不把模拟总线当真实宿主。
5. 按 POWER_BUDGET 记录 A–F、真实 P95、CPU/PSS、网络、唤醒、8h/24h 和整机功耗；不得以静态 source 上限代替测量。
6. 完成发布范围 A01–A13 后归档真实证据文件、哈希、环境和候选 SHA，由所有者复核，再独立升号；无授权不发布。保持实验路径默认关闭。

本次没有创建 tag/Release，没有远程安装、没有改变用户本机或权限。
