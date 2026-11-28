#!/usr/bin/env python3
import sys
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from preview_widget import LiquidGlassPreviewWidget
from settings_bridge import SettingsBridge, format_rgba, parse_rgba

APP_CSS = """
.lgs-preview-frame {
    border-radius: 16px;
    border: 1px solid alpha(@borders, 0.8);
}
.lgs-preset-card {
    border-radius: 14px;
    padding: 12px 14px;
    border: 1px solid alpha(@borders, 0.75);
    background-color: alpha(@card_bg_color, 0.92);
}
.lgs-preset-card:hover {
    border-color: @accent_color;
}
.lgs-preset-active {
    border: 2px solid @accent_color;
    background-color: alpha(@accent_bg_color, 0.12);
}
.lgs-badge {
    border-radius: 99px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
    background-color: alpha(@accent_bg_color, 0.18);
    color: @accent_color;
}
"""


class LiquidGlassWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title='Liquid Glass Studio · 液态玻璃管理器')
        self.set_default_size(980, 740)
        self.set_size_request(760, 560)

        self.bridge = SettingsBridge()
        self._syncing_ui = False
        self._slider_handlers = []
        self._switch_bindings = []
        self._color_bindings = []
        self._preset_cards = {}

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar)

        self._stack = Adw.ViewStack()
        toolbar.set_content(self._stack)

        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        switcher = Adw.ViewSwitcher(stack=self._stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        # Header controls: Test Notification + Master Enable Switch
        notif_btn = Gtk.Button(label='测试通知')
        notif_btn.set_tooltip_text('发送一条原生测试通知以体验液态玻璃悬浮与点击效果')
        notif_btn.connect('clicked', self._on_test_notification)
        header.pack_end(notif_btn)

        self._master_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._master_switch.set_tooltip_text('全局启用 / 暂停液态玻璃引擎')
        self.bridge.settings.bind('enabled', self._master_switch, 'active', Gio.SettingsBindFlags.DEFAULT)
        header.pack_end(self._master_switch)

        # Build the 4 pages
        self._build_overview_page()
        self._build_material_page()
        self._build_surfaces_page()
        self._build_power_page()

        self.bridge.settings.connect('changed', self._on_settings_changed)
        self._refresh_all_ui()
        self._refresh_telemetry()

        # Lightweight 3s telemetry refresh only while window is visible
        self._telemetry_timer_id = GLib.timeout_add_seconds(3, self._on_telemetry_tick)
        self.connect('close-request', self._on_close_request)

    def _on_close_request(self, _win):
        if getattr(self, '_telemetry_timer_id', 0):
            GLib.source_remove(self._telemetry_timer_id)
            self._telemetry_timer_id = 0
        return False

    def _on_telemetry_tick(self):
        if self.is_visible():
            self._refresh_telemetry()
        return True

    def _show_toast(self, message: str):
        self._toast_overlay.add_toast(Adw.Toast.new(message))

    def _wrap_page(self, child: Gtk.Widget) -> Gtk.ScrolledWindow:
        clamp = Adw.Clamp(maximum_size=880, tightening_threshold=640)
        clamp.set_margin_top(16)
        clamp.set_margin_bottom(24)
        clamp.set_margin_start(18)
        clamp.set_margin_end(18)
        clamp.set_child(child)

        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scrolled.set_child(clamp)
        return scrolled

    def _add_switch_row(self, group: Adw.PreferencesGroup, key: str, title: str, subtitle: str):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        self.bridge.settings.bind(key, row, 'active', Gio.SettingsBindFlags.DEFAULT)
        group.add(row)
        return row

    def _add_slider_row(
        self,
        group: Adw.PreferencesGroup,
        key: str,
        title: str,
        subtitle: str,
        vmin: float,
        vmax: float,
        step: float,
        digits: int = 2,
        is_int: bool = False,
        mark_custom: bool = True,
    ):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        adj = Gtk.Adjustment(lower=vmin, upper=vmax, step_increment=step, page_increment=step * 5)
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_size_request(210, -1)
        scale.set_draw_value(True)
        scale.set_digits(0 if is_int else digits)
        scale.set_value_pos(Gtk.PositionType.LEFT)
        scale.set_valign(Gtk.Align.CENTER)

        def on_val_changed(sc):
            if self._syncing_ui:
                return
            val = int(round(sc.get_value())) if is_int else float(round(sc.get_value(), digits))
            self.bridge.set_value(key, val, mark_custom=mark_custom)

        scale.connect('value-changed', on_val_changed)
        row.add_suffix(scale)
        group.add(row)
        self._slider_handlers.append((key, scale, is_int))
        return row

    def _add_combo_row(
        self,
        group: Adw.PreferencesGroup,
        key: str,
        title: str,
        subtitle: str,
        options: list[tuple[str, str]],
        mark_custom: bool = False,
        on_change=None,
    ):
        model = Gtk.StringList.new([label for _, label in options])
        row = Adw.ComboRow(title=title, subtitle=subtitle, model=model)

        def on_selected(r, _pspec):
            if self._syncing_ui:
                return
            idx = r.get_selected()
            if 0 <= idx < len(options):
                val = options[idx][0]
                self.bridge.set_value(key, val, mark_custom=mark_custom)
                if on_change:
                    on_change(val)

        row.connect('notify::selected', on_selected)
        group.add(row)
        self._switch_bindings.append((key, row, options))
        return row

    # ---------------- Page 1: Overview & Live Preview ----------------
    def _build_overview_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        preview_group = Adw.PreferencesGroup(
            title='实时交互预览画布（顶栏静态 + 触碰即渲模拟）',
            description='将鼠标悬停或点击顶栏按钮、Dock 胶囊、图标或通知横幅，体验“平时极简静态 · 触碰瞬时液态流光”',
        )
        frame = Gtk.Frame(css_classes=['lgs-preview-frame'])
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        self._preview = LiquidGlassPreviewWidget()
        frame.set_child(self._preview)
        preview_group.add(frame)
        box.append(preview_group)

        # Preset cards
        preset_group = Adw.PreferencesGroup(
            title='风格预设',
            description='一键切换贴合 iOS 27 / iOS 26 的液态玻璃配方，或切换到零功耗纯 CSS 方案',
        )
        flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=3,
            min_children_per_line=2,
            column_spacing=10,
            row_spacing=10,
            homogeneous=True,
        )
        for preset in self.bridge.presets:
            pid = preset['id']
            btn = Gtk.Button(css_classes=['lgs-preset-card', 'flat'])
            btn.connect('clicked', self._on_preset_clicked, pid)

            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            title_lbl = Gtk.Label(label=preset['name'], xalign=0, hexpand=True)
            title_lbl.add_css_class('heading')
            badge_lbl = Gtk.Label(label=preset.get('badge', ''), css_classes=['lgs-badge'])
            top_row.append(title_lbl)
            top_row.append(badge_lbl)

            sub_lbl = Gtk.Label(label=preset['subtitle'], xalign=0, wrap=True)
            sub_lbl.add_css_class('dim-label')
            sub_lbl.add_css_class('caption')

            vbox.append(top_row)
            vbox.append(sub_lbl)
            btn.set_child(vbox)
            flow.append(btn)
            self._preset_cards[pid] = btn

        preset_group.add(flow)
        box.append(preset_group)

        # Live runtime status summary
        status_group = Adw.PreferencesGroup(title='实时功耗与渲染遥测')
        self._row_effective = Adw.ActionRow(title='当前运行策略', subtitle='检测中…')
        self._row_power = Adw.ActionRow(title='电源与功耗配置', subtitle='检测中…')
        self._row_gpu = Adw.ActionRow(title='着色器实时状态', subtitle='检测中…')
        status_group.add(self._row_effective)
        status_group.add(self._row_power)
        status_group.add(self._row_gpu)
        box.append(status_group)

        page = self._stack.add_titled(self._wrap_page(box), 'overview', '总览与预览')
        page.set_icon_name('view-reveal-symbolic')

    def _add_color_row(
        self,
        group: Adw.PreferencesGroup,
        key: str,
        title: str,
        subtitle: str,
        mark_custom: bool = True,
    ):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        dialog = Gtk.ColorDialog(with_alpha=True)
        btn = Gtk.ColorDialogButton(dialog=dialog, valign=Gtk.Align.CENTER)

        def on_rgba(b, _pspec):
            if self._syncing_ui:
                return
            rgba = b.get_rgba()
            self.bridge.set_value(
                key,
                format_rgba(rgba.red, rgba.green, rgba.blue, rgba.alpha),
                mark_custom=mark_custom,
            )

        btn.connect('notify::rgba', on_rgba)
        row.add_suffix(btn)
        group.add(row)
        self._color_bindings.append((key, btn))
        return row

    # ---------------- Page 2: Optical Material & Shimmer ----------------
    def _build_material_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        g1 = Adw.PreferencesGroup(
            title='iOS 27 通透度与明暗色彩（Clear ↔ Tinted）',
            description='支持亮色与暗色桌面独立调色，平衡透明玻璃美感与文字对比度',
        )
        self._add_slider_row(g1, 'tint-strength', '着色浓度 (Clear ↔ Tinted)', '值越高文字对比度越强，越低越接近透明水晶', 0.0, 0.85, 0.01)
        self._add_color_row(g1, 'tint-color', '亮色模式玻璃染色', '浅色壁纸/主题下的玻璃基底色调与溢光底色')
        self._add_switch_row(g1, 'adaptive-theme-tint', '明暗主题自动切换色调', '系统处于深色模式时自动启用下方暗色玻璃配色')
        self._add_color_row(g1, 'dark-mode-tint-color', '暗色模式玻璃染色', '深色模式下更沉稳通透的暗灰/幽蓝玻璃底色')
        self._add_slider_row(g1, 'blur-radius', '内部模糊半径', 'iOS 27 推荐 3–8 px；0 表示纯折射不模糊', 0, 32, 1, is_int=True)
        self._add_slider_row(g1, 'corner-radius', '玻璃胶囊圆角', '统一应用于 Dock 边缘光圈、通知横幅与悬浮预览卡片', 6, 40, 1, is_int=True)
        box.append(g1)

        g_shim = Adw.PreferencesGroup(
            title='流光与炫彩边缘（事件触发 · 闲置 0 功耗）',
            description='只在鼠标进入或点击时触发一次边缘流光扫掠与局部高光染色，动画结束立即停绘，绝不后台死循环',
        )
        self._add_combo_row(
            g_shim,
            'shimmer-style',
            '流光色系风格',
            '默认关闭流光以保持克制内敛；开启后仅在触碰时绘制，闲置 0 功耗',
            [
                ('none', '关闭流光（克制内敛 · 默认）'),
                ('crystal', '纯白水晶（iOS 27 微弱边光）'),
                ('aurora', '极光双色（冰蓝 ↔ 紫罗兰）'),
                ('warm-gold', '暖金琥珀（贴合暖调 Dock）'),
                ('prism', '棱镜彩虹（柔彩分光流光）'),
                ('custom', '自定义双色渐变'),
            ],
            mark_custom=True,
            on_change=self._on_shimmer_style_changed,
        )
        self._row_shim_primary = self._add_color_row(g_shim, 'shimmer-primary-color', '自定义流光主色', '在“自定义双色渐变”模式下作为左/上侧流光主色')
        self._row_shim_secondary = self._add_color_row(g_shim, 'shimmer-secondary-color', '自定义流光辅色', '在“自定义双色渐变”模式下作为右/下侧流光辅色')
        self._row_shim_intensity = self._add_slider_row(g_shim, 'shimmer-intensity', '流光饱和度与亮度', '控制边缘流光和色带的显眼程度', 0.0, 1.0, 0.02)
        self._row_shim_sweep = self._add_switch_row(g_shim, 'shimmer-sweep-on-touch', '触碰一次性扫光（Shimmer Sweep）', '鼠标移入或点击瞬间沿边缘扫过一道流光，扫完即停')
        self._row_shim_sweep_dur = self._add_slider_row(g_shim, 'shimmer-sweep-duration-ms', '扫光时长 (ms)', '一次性边缘流光划过控件的持续时间', 160, 900, 20, is_int=True)
        self._row_shim_band_width = self._add_slider_row(g_shim, 'shimmer-band-width', '流光光带宽度', '扫光高亮波峰的宽窄程度', 0.08, 0.65, 0.02)
        box.append(g_shim)

        g2 = Adw.PreferencesGroup(
            title='透镜折射与色散（Snell Optics）',
            description='控制玻璃边缘弯曲背景光线的幅度与棱镜色散',
        )
        self._add_slider_row(g2, 'refraction-strength', '边缘折射强度', '模拟透镜弯曲光线程度（0 关闭折射）', 0.0, 1.0, 0.01)
        self._add_slider_row(g2, 'bezel-width', '透镜边框宽度', '折射与高光从边缘向内渗透的像素宽度', 6, 80, 1, is_int=True)
        self._add_slider_row(g2, 'glass-thickness', '虚拟玻璃厚度', '控制边缘折射落差曲线陡峭度', 0.3, 5.0, 0.05)
        self._add_slider_row(g2, 'rim-spread', '边缘折射扩散度', '折射在边缘与内部之间的过渡范围', 1.0, 6.5, 0.1)
        self._add_slider_row(g2, 'rgb-fringing', '棱镜 RGB 色散', '边缘微弱红蓝分光效果（iOS 27 建议 0.06–0.12）', 0.0, 0.6, 0.01)
        self._add_slider_row(g2, 'snell-curve', '斯涅尔透镜曲率', '模拟 iOS 27 曲面玻璃边缘凸起折射轮廓', 0.0, 1.0, 0.02)
        self._add_slider_row(g2, 'refraction-reach', '折射向内渗透深度', '边缘折射越过圆角向中心延伸的像素', 0, 48, 1, is_int=True)
        self._add_slider_row(g2, 'fresnel-width', '菲涅尔光环宽度', '边缘高光环带的粗细倍率', 0.5, 5.0, 0.1)
        self._add_slider_row(g2, 'dock-glass-boost', 'Dock 玻璃折射增强倍率', '单独加强底部 Dock 胶囊的折射与高光显眼度', 0.6, 1.8, 0.05)
        box.append(g2)

        g3 = Adw.PreferencesGroup(
            title='镜面高光与轮廓（iOS 27 克制光照）',
            description='锚定在结构边缘的菲涅尔反光与亮/暗背景边界线',
        )
        self._add_slider_row(g3, 'fresnel-gloss', '菲涅尔边缘高光', '结构边缘的定向玻璃反光强度', 0.0, 1.0, 0.01)
        self._add_slider_row(g3, 'fresnel-angle', '光照角度 (°)', '0° 照亮顶部与底部对边；可微调侧向斜光', -180, 180, 5, is_int=True)
        self._add_slider_row(g3, 'specular-strength', '镜面高光亮度', '鼠标触碰与边缘高光叠加的锐利亮线', 0.0, 1.0, 0.01)
        self._add_slider_row(g3, 'edge-border', '细暗轮廓描边', '增强浅色窗口上方玻璃边缘的清晰度', 0.0, 1.0, 0.01)
        self._add_slider_row(g3, 'edge-glow', '环境色溢光', '玻璃边缘吸收底部桌面彩光的效果', 0.0, 1.0, 0.01)
        self._add_slider_row(g3, 'frost-noise', '微磨砂噪点（默认 0 省电）', '大于 0 时会额外开启一层 Blur my Shell 噪点 Pass', 0.0, 0.35, 0.01)
        box.append(g3)

        page = self._stack.add_titled(self._wrap_page(box), 'material', '材质与流光')
        page.set_icon_name('applications-graphics-symbolic')

    # ---------------- Page 3: Surfaces & Interactive Physics ----------------
    def _build_surfaces_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        g_dock = Adw.PreferencesGroup(
            title='Dock 与悬浮预览（基于现有 Dash to Dock 样式）',
            description='完整保留你现有的悬浮胶囊、角标和智能隐藏行为，仅注入液态玻璃材质与触碰交互',
        )
        self._add_switch_row(g_dock, 'apply-dock', 'Dock 胶囊底座', '给 Dash to Dock 底座注入液态玻璃折射管线与高光边框')
        self._add_switch_row(g_dock, 'dock-preserve-tint', '保留原 Dock 背景色调', '开启后保留你当前暖调半透明底色，仅叠加液态玻璃边光')
        self._add_switch_row(g_dock, 'apply-dock-icons', 'Dock 应用图标悬浮 / 点击玻璃化', '鼠标碰触图标时才激活局部高光透镜与微胀弹性回弹')
        self._add_switch_row(g_dock, 'apply-dock-preview', 'Dock 悬浮预览窗（Dock Hover Preview）', '将预览弹窗及窗口缩略卡片统一为液态玻璃材质')
        box.append(g_dock)

        g_topbar = Adw.PreferencesGroup(
            title='顶栏（Top Bar · 平时静态省电 + 悬浮触碰液态）',
            description='平时使用静态壁纸/纯 CSS 玻璃保持极低功耗，鼠标悬停在顶栏及按钮上才亮起液态玻璃胶囊与流光',
        )
        self._add_switch_row(g_topbar, 'apply-top-bar', '启用顶栏液态玻璃', '开启后给 GNOME 顶部状态栏应用静态玻璃底座与交互边光')
        self._add_combo_row(
            g_topbar,
            'top-bar-style',
            '顶栏静态样式',
            '静态壁纸通栏与悬浮玻璃岛均在闲置时零重绘，纯 CSS 则完全免除着色器',
            [
                ('static-glass', '静态壁纸通栏玻璃（极低功耗 · 最兼容）'),
                ('floating-pill', '顶部悬浮玻璃岛（圆角边距胶囊）'),
                ('eco-css', '纯 CSS 零 GPU 静态玻璃'),
            ],
        )
        self._add_switch_row(
            g_topbar,
            'top-bar-touch-liquid',
            '悬浮才激活顶栏液态胶囊与流光',
            '鼠标移到顶栏或按钮（工作区/时间/Quick Chat/托盘）时才激活流光，移开即卸载',
        )
        self._add_color_row(g_topbar, 'top-bar-tint-color', '顶栏玻璃底色', '用于调节顶栏静态玻璃的冷暖基调', mark_custom=False)
        self._add_slider_row(g_topbar, 'top-bar-opacity', '顶栏底色不透明度', '适当提高可确保全屏浅色窗口时顶栏白字清晰可读', 0.0, 0.85, 0.02, mark_custom=False)
        box.append(g_topbar)

        g_notif = Adw.PreferencesGroup(
            title='弹窗与概览场景',
            description='保持通知正文文字锐利清晰，仅对玻璃底层与交互边缘做光学处理',
        )
        self._add_switch_row(g_notif, 'apply-notifications', '桌面通知横幅（Notification Banners）', '弹出横幅带玻璃边光，鼠标悬停/点击时实时亮起透镜高光')
        self._add_switch_row(g_notif, 'apply-notification-center', '通知中心与日历抽屉', '展开顶栏时间/通知抽屉时应用液态玻璃表面与消息卡片高光')
        self._add_switch_row(g_notif, 'apply-quick-settings', '快捷设置面板与弹出菜单', '右上角快捷开关面板、子菜单与按钮按压玻璃反馈')
        self._add_switch_row(g_notif, 'apply-panel-menus', '顶栏全部图标弹窗（应用 / 位置 / 剪贴板 / 监控等）', '点击顶栏任意图标弹出的菜单均套用实时下层窗口玻璃与悬浮胶囊')
        self._add_switch_row(g_notif, 'apply-overview-glass', '概览与应用网格玻璃（搜索框 / 文件夹 / 概览 Dock）', '仅在打开概览时生效，退出后零残余开销')
        box.append(g_notif)

        g_phys = Adw.PreferencesGroup(
            title='悬浮与点击流体交互参数',
            description='所有交互动画均采用事件驱动，动画结束即停止重绘，静止时 0 CPU/GPU 占用',
        )
        self._add_switch_row(g_phys, 'hover-specular-follow', '鼠标位置高光跟随', '仅在鼠标位于控件内部移动时更新透镜高光焦点，移开立即断开监听')
        self._add_slider_row(g_phys, 'hover-scale', '悬浮微胀比例', '鼠标悬停在图标或通知卡片时的轻微放大倍率', 1.0, 1.16, 0.01)
        self._add_slider_row(g_phys, 'press-scale', '点击按压下沉比例', '鼠标按下瞬间的弹性压缩倍率', 0.85, 1.0, 0.01)
        self._add_slider_row(g_phys, 'press-refraction-boost', '点击高光收紧强化', '按下时边缘光圈变锐并额外增强的镜面高光强度', 0.0, 0.8, 0.02)
        self._add_slider_row(g_phys, 'spring-duration-ms', '弹性过渡时长 (ms)', '悬浮与回弹动画时间（越短越省电跟手）', 90, 350, 10, is_int=True)
        box.append(g_phys)

        page = self._stack.add_titled(self._wrap_page(box), 'surfaces', '应用与交互')
        page.set_icon_name('preferences-desktop-display-symbolic')

    # ---------------- Page 4: Power & Ecosystem ----------------
    def _build_power_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        g_render = Adw.PreferencesGroup(
            title='触碰即渲 · 零闲置功耗策略',
            description='控制 GLSL 着色器与背景捕获何时介入渲染，确保静止桌面零额外功耗',
        )
        self._add_combo_row(
            g_render,
            'render-mode',
            '渲染触发模式',
            '默认“触碰即渲”：平时完全卸载交互着色器，仅触碰瞬间渲染',
            [
                ('touch-only', '触碰即渲 · 闲置不渲染（推荐低功耗）'),
                ('adaptive', '智能动态折射 · 全时开启背景实时采样'),
                ('eco-css', '纯 CSS 省电模式 · 零 GLSL 着色器'),
            ],
        )
        self._add_slider_row(
            g_render, 'idle-cooldown-ms', '离开后休眠延迟 (ms)',
            '鼠标离开控件并完成回弹后，彻底从场景树卸载着色器的等待时间',
            80, 1200, 20, is_int=True, mark_custom=False,
        )
        self._add_combo_row(
            g_render,
            'idle-dock-backdrop',
            '闲置时 Dock 背景处理',
            '决定鼠标未触碰 Dock 时，底座是否保留静态壁纸折射或纯 CSS',
            [
                ('smart-live', '智能按需底层折射 · 自动隐藏时零功耗（推荐）'),
                ('static-glass', '静态壁纸玻璃（0 每帧采样，极省电）'),
                ('css-only', '仅纯 CSS 玻璃（完全关闭底座 Blur my Shell）'),
                ('keep-dynamic', '保持动态窗口折射（耗电较高）'),
            ],
        )
        self._add_switch_row(
            g_render,
            'touch-upgrade-dock-refraction',
            '触碰 Dock 时升级实时窗口折射',
            '仅在鼠标悬停 Dock 期间临时开启动态底层窗口采样，离开即恢复静态省电',
        )
        self._add_switch_row(g_render, 'popup-live-backdrop', '弹窗实时折射下层实际窗口（关闭时 0 功耗）', '仅在弹窗打开瞬间采样背后实际应用窗口，关闭后零重绘')
        self._add_switch_row(g_render, 'dock-live-backdrop-when-autohide', 'Dock 开启自动隐藏时折射下层实际窗口', '检测到 Dash to Dock 自动隐藏时启用真实底层窗口折射，隐藏期间零开销')
        box.append(g_render)

        g_bat = Adw.PreferencesGroup(
            title='电池与系统省电联动（UPower + PowerProfiles）',
            description='自动感知交流电源 / 电池供电、剩余电量及 Ubuntu 电源模式并动态降级',
        )
        self._add_switch_row(g_bat, 'battery-auto-downgrade', '电池供电自动限制渲染档位', '拔掉电源后限制最高渲染强度以延长续航')
        self._add_combo_row(
            g_bat,
            'battery-target-mode',
            '电池供电最高允许模式',
            '使用电池时自动封顶到此模式',
            [
                ('touch-only', '触碰即渲模式（推荐）'),
                ('eco-css', '纯 CSS 省电模式'),
                ('paused', '暂停全部效果'),
            ],
        )
        self._add_slider_row(
            g_bat, 'low-battery-threshold', '低电量保护阈值 (%)',
            '电池低于此百分比时自动切换至极致省电',
            5, 50, 5, is_int=True, mark_custom=False,
        )
        self._add_combo_row(
            g_bat,
            'low-battery-mode',
            '低电量保护动作',
            '触发低电量阈值时执行的策略',
            [
                ('eco-css', '降级为纯 CSS 省电玻璃'),
                ('paused', '完全暂停液态玻璃效果'),
            ],
        )
        self._add_switch_row(
            g_bat,
            'respect-power-saver',
            '跟随系统“省电模式”（Power Saver）',
            '当顶栏电源切换为“省电”时自动降级为零着色器开销',
        )
        box.append(g_bat)

        g_eco = Adw.PreferencesGroup(
            title='生态协同与组件状态',
            description='与你现有的 Dash to Dock、Blur my Shell v78 和 Dock Hover Preview 联动管理',
        )
        self._add_switch_row(
            g_eco,
            'sync-blur-my-shell',
            '自动同步参数到 Blur my Shell v78',
            '自动备份原配置，并写入精简无冗余 Pass 的 Liquid Glass 管线',
        )

        self._ext_rows = {}
        ext_names = [
            ('liquid-glass-studio@lbg2002.github.io', 'Liquid Glass Studio 核心扩展'),
            ('dash-to-dock@micxgx.gmail.com', 'Dash to Dock 底座扩展'),
            ('blur-my-shell@aunetx', 'Blur my Shell (v78 折射管线引擎)'),
            ('dock-hover-preview@kaleabcodes.dev', 'Dock Hover Preview 悬浮预览扩展'),
        ]
        for uuid, label in ext_names:
            r = Adw.ActionRow(title=label, subtitle='检查中…')
            if uuid == 'liquid-glass-studio@lbg2002.github.io':
                enable_btn = Gtk.Button(label='启用扩展', valign=Gtk.Align.CENTER)
                enable_btn.connect('clicked', self._on_enable_extension)
                r.add_suffix(enable_btn)
                self._enable_ext_btn = enable_btn
            g_eco.add(r)
            self._ext_rows[uuid] = r

        actions_row = Adw.ActionRow(title='配置同步与还原', subtitle='可随时立即同步、还原 Blur my Shell 原始备份或重置全部参数')
        btn_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)

        sync_btn = Gtk.Button(label='立即同步')
        sync_btn.connect('clicked', self._on_force_sync)
        restore_btn = Gtk.Button(label='还原 BMS 备份')
        restore_btn.connect('clicked', self._on_restore_bms)
        reset_btn = Gtk.Button(label='重置默认', css_classes=['destructive-action'])
        reset_btn.connect('clicked', self._on_reset_defaults)

        btn_box.append(sync_btn)
        btn_box.append(restore_btn)
        btn_box.append(reset_btn)
        actions_row.add_suffix(btn_box)
        g_eco.add(actions_row)
        box.append(g_eco)

        page = self._stack.add_titled(self._wrap_page(box), 'power', '省电与协同')
        page.set_icon_name('battery-good-symbolic')

    # ---------------- Sync & Event Handlers ----------------
    def _on_settings_changed(self, _settings, key: str):
        if key in ('runtime-status-json', 'bms-backup-json'):
            return
        self._refresh_all_ui()
        self._refresh_telemetry()

    def _refresh_all_ui(self):
        cfg = self.bridge.get_snapshot()
        power_state = self.bridge.query_system_power()
        self._preview.update_state(cfg, power_state)

        self._syncing_ui = True
        try:
            for key, scale, is_int in self._slider_handlers:
                val = cfg.get(key)
                if val is not None:
                    scale.set_value(float(val))

            for key, combo, options in self._switch_bindings:
                cur = cfg.get(key)
                idx = next((i for i, (v, _) in enumerate(options) if v == cur), 0)
                combo.set_selected(idx)

            for key, btn in self._color_bindings:
                r, g, b, a = parse_rgba(cfg.get(key, 'rgba(255,255,255,0.22)'))
                rgba = Gdk.RGBA()
                rgba.red, rgba.green, rgba.blue, rgba.alpha = r, g, b, a
                btn.set_rgba(rgba)

            active_preset = cfg.get('preset', '')
            for pid, card in self._preset_cards.items():
                if pid == active_preset:
                    card.add_css_class('lgs-preset-active')
                else:
                    card.remove_css_class('lgs-preset-active')

            shimmer_style = cfg.get('shimmer-style', 'none')
            shimmer_enabled = shimmer_style != 'none'
            is_custom_shimmer = shimmer_style == 'custom'
            sweep_enabled = shimmer_enabled and bool(cfg.get('shimmer-sweep-on-touch', False))
            self._row_shim_primary.set_sensitive(is_custom_shimmer)
            self._row_shim_secondary.set_sensitive(is_custom_shimmer)
            self._row_shim_intensity.set_sensitive(shimmer_enabled)
            self._row_shim_sweep.set_sensitive(shimmer_enabled)
            self._row_shim_sweep_dur.set_sensitive(sweep_enabled)
            self._row_shim_band_width.set_sensitive(sweep_enabled)
        finally:
            self._syncing_ui = False

    def _on_shimmer_style_changed(self, style: str):
        if style == 'none':
            self.bridge.set_value('shimmer-sweep-on-touch', False, mark_custom=True)
        else:
            if self.bridge.settings.get_double('shimmer-intensity') <= 0.01:
                self.bridge.set_value('shimmer-intensity', 0.55, mark_custom=True)

    def _refresh_telemetry(self):
        st = self.bridge.get_runtime_status()
        cfg = self.bridge.get_snapshot()
        self._preview.update_state(cfg, {
            'onBattery': st.get('onBattery', False),
            'batteryPercent': st.get('batteryPercent', -1),
            'powerProfile': st.get('powerProfile', 'balanced'),
        })

        mode_names = {
            'touch-only': '触碰即渲（闲置零开销）',
            'adaptive': '智能动态折射',
            'eco-css': '纯 CSS 零着色器省电',
            'paused': '已暂停',
        }
        m = mode_names.get(st.get('effectiveMode', 'touch-only'), '触碰即渲')
        self._row_effective.set_subtitle(f"{m} — {st.get('reason', '')}")

        bat_text = (
            f"电池供电 ({round(st['batteryPercent'])}%)"
            if st.get('onBattery') and st.get('batteryPercent', -1) >= 0
            else ('电池供电' if st.get('onBattery') else '交流电源插电中')
        )
        prof_map = {'power-saver': '省电模式', 'balanced': '平衡模式', 'performance': '性能模式'}
        prof = prof_map.get(st.get('powerProfile', 'balanced'), st.get('powerProfile', 'balanced'))
        self._row_power.set_subtitle(f'{bat_text} · 系统性能档位：{prof}')

        if st.get('dbusConnected'):
            self._row_gpu.set_subtitle(
                f"当前活跃交互着色器：{st.get('activeEffects', 0)} 个 · "
                f"已纳管交互节点：{st.get('boundActors', 0)} 个 · "
                f"Dock：{'已连接' if st.get('dockDetected') else '等待出现'} · "
                f"BMS 同步：{'已同步' if st.get('bmsSynced') else '未同步'}"
            )
        else:
            self._row_gpu.set_subtitle(
                '桌面扩展当前未在会话中激活（如刚首次安装扩展，注销重登一次即可在 GNOME 50 中生效；上方预览画布已可实时调试全部参数）'
            )

        ext_infos = self.bridge.get_extension_infos()
        for uuid, row in self._ext_rows.items():
            info = ext_infos.get(uuid, {})
            row.set_subtitle(f"{uuid} · {info.get('state', '未知')}")
        core_info = ext_infos.get('liquid-glass-studio@lbg2002.github.io', {})
        if hasattr(self, '_enable_ext_btn'):
            self._enable_ext_btn.set_sensitive(not core_info.get('active', False))
            self._enable_ext_btn.set_label('已运行' if core_info.get('active') else '启用扩展')

    def _on_preset_clicked(self, _btn, preset_id: str):
        if self.bridge.apply_preset(preset_id):
            self._show_toast(f'已应用预设：{preset_id}')

    def _on_test_notification(self, _btn):
        if self.bridge.send_test_notification():
            self._show_toast('已发送测试通知横幅，请将鼠标移到通知上查看效果')
        else:
            self._show_toast('无法发送桌面通知')

    def _on_enable_extension(self, _btn):
        ok, msg = self.bridge.enable_extension()
        self._show_toast(msg)
        self._refresh_telemetry()

    def _on_force_sync(self, _btn):
        if self.bridge.call_extension_dbus('ForceSync'):
            self._show_toast('已立即同步全部液态玻璃参数到桌面和 Blur my Shell')
        else:
            self._show_toast('已保存 GSettings 参数（扩展激活后自动生效）')
        self._refresh_telemetry()

    def _on_restore_bms(self, _btn):
        if self.bridge.call_extension_dbus('RestoreBmsBackup'):
            self._show_toast('已还原 Blur my Shell 原始备份配置')
        else:
            self._show_toast('未找到可还原的运行中备份或扩展未激活')
        self._refresh_telemetry()

    def _on_reset_defaults(self, _btn):
        self.bridge.reset_defaults()
        self._show_toast('已恢复默认 iOS 27 低功耗液态玻璃参数')


class LiquidGlassApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id='io.github.lbg2002.LiquidGlassStudio.Manager',
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )

    def do_startup(self):
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(APP_CSS)
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def do_activate(self):
        win = self.get_active_window()
        if not win:
            win = LiquidGlassWindow(self)
        win.present()


def main():
    app = LiquidGlassApp()
    return app.run(sys.argv)


if __name__ == '__main__':
    raise SystemExit(main())
