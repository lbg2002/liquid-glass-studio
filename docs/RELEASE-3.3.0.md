# Liquid Glass Studio v3.3.0

## 更新内容

- **昼夜玻璃背景色与文字色分离及高对比默认配色**：
  - 新增 `light-mode-text-color` 与 `dark-mode-text-color`，并调整白天默认底色（`rgba(245,248,254,0.74)` + 深炭墨文字）与晚上默认底色（`rgba(22,27,39,0.78)` + 柔亮雪白文字），彻底解决深浅主题下黑底黑字或看不清的问题。
  - 修复 `WallpaperEngine` 在深色模式下误覆盖白天底色的问题；`BmsCoordinator` 同步遵循系统深浅色切换；设置顶部实时预览画布支持一键切换「系统 / 白天 / 晚上」效果。
- **通知栏无边框沉浸模式与局部玻璃悬浮反馈**：
  - 移除顶栏整条上下边界发光横条，悬停顶栏按钮时仅在对应按钮局部亮起胶囊玻璃质感。
  - 新增「通知栏无边框沉浸模式（手机状态栏风格）」（`top-bar-borderless`），图标与灵动岛直接悬浮于桌面或窗口上方。
- **设置分类重组与交互式教学模式**：
  - 侧边栏重排为「上手与引导 / 视觉与配色 / 灵动岛与日常 / 文件与跨设备 / 性能与系统」五大类，高频开关前置并收纳进阶尺寸微调。
  - 新增顶栏「教学模式」（`tutorial-mode`）开关与「新手教学向导」页面，提供 5 项核心功能速通引导和各页折叠提示卡。
- **天气设备级定位（GeoClue2 · 非 IP 定位）**：
  - 支持通过系统 `org.freedesktop.GeoClue2`（及 `/etc/geolocation` 静态坐标回退）读取设备真实坐标并逆地理编码匹配城市与气象站，不再受代理或宽带出口 IP 干扰。
  - 天气设置页新增系统位置服务开关与「立即检测设备位置」按钮。
- **中转站华为超级终端风格球形流转（LocalSend v2.1/v2.2 后台直传）**：
  - 文件右键菜单新增「流转到设备…」（支持多选批量），呼出球形流转浮窗，支持拖曳中心球磁吸或单击设备球直接发起发送，并在中心球、设备球进度环与底部进度条实时显示传输百分比和速率。
  - 客户端内置自签名 EC mTLS 证书、`POST /api/localsend/v2/register` 握手、物理网卡过滤（跳过虚拟/代理网卡）、ARP + 局域网并发探测及按物理接口绑定的 UDP 组播发现。

## 已验证与检查

- `glib-compile-schemas --strict extension/schemas`、`node --input-type=module --check` 与 `python3 -m py_compile` 全部通过。
- 通过单元测试：`tests/test_app_bridge.py`、`tests/test_drop_hub.py`、`tests/test_localsend_client.py`、`tests/test_device_location.py`、`tests/test_weather_model.js`、`tests/test_island_logic.js`、`tests/test_power_policy.js`、`tests/test_maintenance.py`、`tests/test_lb_release_guard.py`、`tests/test_review_install.py` 与 GTK4 窗口/流转浮窗隔离烟雾测试。
- 实机局域网探测验证通过（`https` mTLS 发现本地 LocalSend 设备），Drop Hub 托管进程已重启加载最新客户端。

## 更新与回退

- 源码归档：`liquid-shell-3.3.0.tar.gz`，可通过 `sha256sum -c SHA256SUMS` 校验。
- 已安装本地 Git 检出的用户可直接在「关于 → 检查更新」或执行 `git pull && ./install.sh`，并注销重登一次 GNOME 会话以加载最新扩展 JS。
- 如需回退到上一版本，可使用应用内「恢复上个版本」或切换回 [v3.2.3](https://github.com/lbg2002/liquid-glass-studio/releases/tag/v3.2.3)。
