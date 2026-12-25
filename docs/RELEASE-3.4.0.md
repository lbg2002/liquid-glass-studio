# Liquid Glass Studio 3.4.0

适用于 GNOME Shell 50。扩展版本号 32，保留现有配置、预设和应用联动权限。

## 使用变化

- 在设置窗口按 **Ctrl+F** 搜索「过渡动画」「鲸游」「LocalSend」或「检查更新」。支持跳转到具体参数、展开进阶分组和短暂高亮。每页独立记住本次会话中的预览开关。
- 设置页采用彩色分组图标、圆角列表和六套预设色样。预览适配中文字体、深浅色与窄窗。通知应用列表首次进入时再加载。
- 「灵动岛外观 → 操作与动效」保留五种动画。按胶囊与实际弹层宽度舒展，文字先显现，收起更快。中转站沿吸附边滑入，拖动文件时缩短动效。可从中转站设置直达动效选项。
- 中转站按 **Ctrl+A** 切换当前可见条目的全选状态。修复复用右键菜单时可能把上次选中的文件带入本次发送的问题。
- 预览复用背景，桌面样式相同时跳过重复写盘与重载。减弱动效也可在 GNOME 扩展快捷设置里开启。

## 安装与更新

Git 安装可用「关于 → 检查更新」。关闭中转站、正在运行的传输与本地智能体，更新后注销并重新登录。Git 更新只取得源码，如需跨设备传输，请在「中转站与流转」中构建传输服务，或安装 Rust stable、pkg-config、libssl-dev 和 openssl 后运行 `bash scripts/build-transfer.sh`。

Linux x86_64 新安装推荐下载 **liquid-shell-3.4.0.tar.gz** 与 **SHA256SUMS**，在同一目录运行 `sha256sum -c SHA256SUMS`，解压后在固定位置运行 `./install.sh`。这个附件含编译好的传输服务。GitHub 自动生成的 Source code 压缩包仅含源码。不要直接覆盖另一工作树管理的安装。回退时先停止传输，Git 安装可用维护页的回滚功能，上一版为 [v3.3.3](https://github.com/lbg2002/liquid-glass-studio/releases/tag/v3.3.3)。

## 验证与限制

- [候选代码和回归](https://github.com/lbg2002/liquid-glass-studio/actions/runs/51793103961) · [GTK 隔离窗口检查](https://github.com/lbg2002/liquid-glass-studio/actions/runs/51793100793) · [代码审查和后续建议](https://github.com/lbg2002/liquid-glass-studio/blob/v3.4.0/docs/ISLAND-REVIEW-3.4.md)。
- 跨设备默认按需发送。需要接收时在可信局域网选择「智能待机」并应用。手机发现不稳定、临时 HTTP 端口和网络恢复的专项草稿 [#7](https://github.com/lbg2002/liquid-glass-studio/pull/7) 未合入，手机双向实测尚未通过验收。
- 维护者只授权本次 v3.4.0 在回归和 CI 通过后例外发布。A01–A13 尚未全部验收。日常 GNOME 50 Wayland 动效与拖放、多屏混合缩放、真实升级中断恢复、整机功耗及长时间运行仍需实机验证。原发布检查保持不变。
