# NS-01 · 小特执行说明（review5）

目标仍是荣耀手机与一台 Ubuntu 电脑原生互传。G13 普通 STA 在 802.11 初始认证超时，尚未进入四次握手和 DHCP。本次用 R7000 充当可控 Wi-Fi Direct 组主（GO），让 lbg 做客户端，单独验证 Linux 端能否完成二层连接并恢复网络。成功也不能证明荣耀兼容，失败需按两端阶段定位，不能直接归因于手机。

## 范围与准备

仅限已授权的一次双机校准。先核对本次是否已执行，若已执行或状态不明则停止，核对已有结果。禁止自动重试、回退普通 STA、联系手机、传文件、签发硬件认证、合并 main 或发布。荣耀双向和九项验收仍待通过。

两台电脑先保存工作，各自保持一条活动的受管 Wi-Fi 连接。lbg 全程接有线。R7000 可无有线，组网期间可能完全断网，事后可能需要手动恢复 Wi-Fi 或 VPN。预备离线交换两段文字的方式，例如 U 盘。使用各自本机普通用户终端，不经 SSH，不用 sudo 启动 pyz。密码和 Polkit 由本人在本机处理。

## 执行

工具取自审查分支 6744fb8 对应的 review5 交付包。两端在本提交的仓库根目录执行，校验失败立即停止。

```bash
p=docs/ns-review/tools/LiquidSend-L2.pyz
echo "812113f170156b0fc2e1cd502c449f119cab0723009d49784fe7fa260e7f8701  $p" | sha256sum -c - && /usr/bin/python3 -I -B "$p" --check
```

1. 两端均显示 PACKAGE_INTEGRITY=verified 后，先在 lbg 运行 `/usr/bin/python3 -I -B "$p" lbg`，停在预检后的回车提示。
2. 在 R7000 运行 `/usr/bin/python3 -I -B "$p" R7000`。仅此端允许工具将 review3 或 review4 升级到 review5。已有 review5 只核验。任何一端未通过，另一端在回车提示输入非空文字退出。
3. 两端通过后先在 lbg 回车生成邀请，再在 R7000 回车。按屏幕提示离线交换邀请和加密响应，当面核对指纹。留意组主限时，超时或不匹配即止。不要将交换内容、标识、路径、密码或原始日志发到聊天或仓库。
4. 等待两端清理并独立核对原网络、默认路由和 VPN。异常时保留有线，等待 NetworkManager 回滚和复核（约 150 + 20 秒），必要时本地手动恢复。可在原终端用 `/usr/bin/python3 -I -B "$p" --verify-status '本机实际 ROLLBACK_STATUS 路径'` 复核，不能替代退出后的清理证据。

## 回报

仅报告两端角色、版本、首个失败阶段或成功阶段、GO_AUTHORIZED_CLIENT、L2_SAME_BASE_CLIENT、INDEPENDENT_OBSERVATION、CONTROLLED_L2_MEASUREMENT、退出后 OWNED_CLEANUP_VERIFIED 和网络恢复结果。缺失项标为未知。若二层成功且恢复通过，下一步审查荣耀侧角色协商、参数绑定与时序。若二层失败，先定位本机组主创建、客户端入组或恢复阶段。两种情况均不自动启动手机测试。
