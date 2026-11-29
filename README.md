# Liquid Shell · 液态玻璃与灵动岛引擎

为 **Ubuntu 26.04 / GNOME Shell 50 (Wayland)** 打造的低功耗 **iOS 27 液态玻璃（Liquid Glass）+ 系统级灵动岛（Dynamic Island）** 桌面引擎与可视化管理器。

---

## 核心特性

- **iOS 风格居中液态玻璃灵动岛（Dynamic Island）**
  - **居中独占 & 时钟自动让位**：激活时灵动岛占据屏幕正中央时间位置，自动将 GNOME 顶栏时钟平顺右移至系统状态区旁；结束或关闭灵动岛后时钟自动归位，支持 `自动 / 始终 / 保持居中` 与五档停靠位置。
  - **原地弹性展开**：左键点击胶囊从顶栏正中原地平滑撑大为大圆角液态玻璃控制卡（无菜单尖角），仅在展开瞬间按需开启背景模糊与边缘光学折射，收起后立即销毁着色器。
  - **0 轮询全事件驱动**：通用媒体通过 **MPRIS** 信号实时响应，内置 **`.desktop` 应用索引与网页媒体识别**（B 站 / YouTube / 网易云 / QQ 音乐等浏览器播放自动显示站点名、图标与主题色），支持系统通知整合与**按应用置顶/屏蔽规则**（防与时钟/横幅重叠，支持打开应用/执行通知动作/关闭/清空）；外部应用可通过开放双向 Session D-Bus (`io.github.lbg2002.LiquidShell.Island`，详见 [ISLAND-API.md](docs/ISLAND-API.md)) 推送歌词、强调色、进度条与交互按钮。
- **触碰即渲 · 闲置零开销（Touch-to-Render）**
  - 不做后台全局鼠标轮询，不做死循环流动动画。
  - 鼠标离开控件并完成回弹后（默认 `260 ms`）自动从场景树卸载 `Clutter.Effect` 并断开 `motion-event` 监听，闲置时活跃交互着色器数量为 **0**。
- **真实下层窗口穿透折射 + 极低功耗策略**
  - **全部顶栏弹窗**（应用菜单、位置、日历/通知中心、快捷设置、剪贴板、系统监控及第三方托盘菜单）与通知横幅在关闭时 0 GPU 占用，打开瞬间实时折射背后实际应用窗口（不再只是糊壁纸）。
  - **Dock 智能折射**：配合 `Dash to Dock` 自动隐藏时，隐藏期间 0 GPU 开销，呼出与概览时提供增强曲面透镜折射；也可无缝保留你原有的 Dock 暖色调底色。
  - **顶栏静态 + 悬浮液态**：平时采用极低功耗静态玻璃（支持通栏静态 / 悬浮玻璃岛 / 纯 CSS 三种样式），鼠标滑过顶栏与图标按钮才浮出液态高光胶囊。
  - **概览与应用网格**：仅在进入 GNOME Overview 时挂载搜索框、应用文件夹与概览 Dock 玻璃效果，退出后立即清理卸载。
- **色彩与事件触发流光系统**
  - 支持亮/暗色主题自适应玻璃染色，提供极光双色、纯白水晶、暖金琥珀、棱镜彩虹与自定义双色流光，以及悬停/点击一次性边缘扫光（Shimmer Sweep）。
- **电池与电源模式自动降级**
  - 通过 D-Bus 实时监听 `UPower` 与 `PowerProfiles`，支持电池供电限档、低电量阈值自动切换纯 CSS 省电模式或暂停渲染，以及跟随系统 `power-saver` 模式。
- **独立 GTK4 + Libadwaita 桌面管理器**
  - 内置可交互模拟桌面预览画布（顶栏 / 弹窗 / Dock / 悬浮预览 / 通知横幅），提供 6 套预设与全部光学曲线精细调节。

---

## 环境要求

- **系统与桌面**：Ubuntu 26.04+ / GNOME Shell 50（Wayland / X11）
- **桌面管理器依赖**：Python 3、PyGObject（GTK 4、Libadwaita 1、Cairo）
- **协同扩展（可选但推荐）**：
  - [Blur my Shell](https://github.com/aunetx/blur-my-shell)（v78+，用于底层三管线高斯+斯涅尔折射同步；首次同步前会自动备份原配置，可随时一键还原）
  - [Dash to Dock](https://micheleg.github.io/dash-to-dock/)
  - [Dock Hover Preview](https://github.com/kaleabcodes/dock-hover-preview)

---

## 快速安装

```bash
git clone https://github.com/lbg2002/liquid-glass-studio.git
cd liquid-glass-studio
./install.sh
```

> **Wayland 会话说明**：首次安装后，若运行中的 GNOME Shell 尚未索引到新扩展目录，请**注销并重新登录**一次桌面，然后运行：
> ```bash
> gnome-extensions enable liquid-glass-studio@lbg2002.github.io
> ```

### 启动桌面管理器

在系统应用菜单搜索 **“液态玻璃管理器” / `Liquid Glass Studio`**，或直接执行：

```bash
liquid-glass-studio
```

### 卸载

```bash
./uninstall.sh
```

---

## 打包发布到 GNOME Extensions（extensions.gnome.org）

```bash
./scripts/pack-ego.sh
```

将在 `dist/liquid-glass-studio@lbg2002.github.io.shell-extension.zip` 生成纯扩展安装包（包含编译后的 GSettings schema 与全部扩展模块，可直接上传发布）。

---

## 许可证

本项目采用 **GNU General Public License v3.0 (GPL-3.0)** 开源协议，详见 [LICENSE](LICENSE)。
