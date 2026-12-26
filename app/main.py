#!/usr/bin/env python3
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
if __name__=='__main__':
    sys.path.insert(0,str(APP_DIR.parent/'sdk'))
    from liquid_island.policy import acquire_component_lock,PolicyError
    try:
        # Keep the lease until actual process exit, not just window close.
        _runtime_fd=acquire_component_lock()
    except (OSError,PolicyError) as exc:
        print('Liquid Glass: '+str(exc),file=sys.stderr)
        raise SystemExit(1)

from preview_widget import LiquidGlassPreviewWidget
from settings_bridge import SettingsBridge, format_rgba, parse_rgba
from nmc_locations import add_nmc_location_rows
from device_location import is_system_location_enabled, probe_device_location, set_system_location_enabled
from agent_center import AgentCenter
from maintenance_page import MaintenancePage

# Categorized navigation model shared by wide grouped sidebar and compact DropDown.
NAV_GROUPS = [
    ('上手与引导', [
        ('quickstart', '概览与预设', 'starred-symbolic'),
        ('tutorial', '新手教学向导', 'help-contents-symbolic'),
    ]),
    ('视觉与配色', [
        ('appearance', '昼夜配色与质感', 'applications-graphics-symbolic'),
        ('surfaces', '生效位置与顶栏', 'preferences-desktop-display-symbolic'),
    ]),
    ('灵动岛与日常', [
        ('island', '灵动岛外观', 'media-playback-start-symbolic'),
        ('notifications', '通知与专注', 'preferences-system-notifications-symbolic'),
        ('modules', '硬件事件组件', 'application-x-addon-symbolic'),
        ('weather', '设备定位与天气', 'weather-few-clouds-symbolic'),
    ]),
    ('文件与跨设备', [
        ('hub', '中转站与流转', 'folder-download-symbolic'),
        ('integrations', '应用联动', 'applications-system-symbolic'),
        ('agents', '智能体', 'system-users-symbolic'),
    ]),
    ('性能与系统', [
        ('power', '性能与维护', 'battery-good-symbolic'),
        ('about', '软件更新', 'software-update-available-symbolic'),
    ]),
]
NAV_ITEMS = [item for _, items in NAV_GROUPS for item in items]
PAGE_NAMES = tuple(name for name, _, _ in NAV_ITEMS)
PAGE_LABELS = tuple(label for _, label, _ in NAV_ITEMS)

# Also index common terms that don't occur in page titles. No settings
# values, notification contents, paths or device names enter the index.
SEARCH_ALIASES = {
    'quickstart': '风格 预设 主题 首页',
    'appearance': '模糊 透明 色彩 外观',
    'surfaces': 'dock 顶栏 菜单',
    'notifications': '屏蔽 置顶 勿扰 应用唤起',
    'island': '胶囊 动画 鲸鱼 媒体 歌词',
    'modules': '音量 蓝牙 充电 亮度',
    'weather': '气象 城市 定位 预报',
    'hub': 'localsend liquidsend 文件 接收 手机 跨端流转 传输',
    'integrations': 'bridge chrome 下载 日历 浏览器',
    'agents': 'mcp codex zcode deepseek',
    'power': '电池 节能 省电',
    'about': '关于 版本 升级 检查更新 一键更新 更新内容',
}

APP_CSS = """
.lgs-update-card {
    background-color: @card_bg_color;
    border-radius: 20px;
    box-shadow: 0 1px 3px alpha(black, 0.08);
    padding: 20px;
}
.lgs-update-icon {
    color: @accent_color;
    padding: 10px;
    border-radius: 14px;
    background: alpha(@accent_bg_color, 0.12);
}
.lgs-update-action { padding: 8px 22px; }
.lgs-update-notes {
    background-color: alpha(@window_fg_color, 0.045);
    padding: 14px;
    border-radius: 14px;
}

.lgs-rail { background-color: alpha(@headerbar_bg_color, 0.65); }
.lgs-rail list { background: transparent; padding: 0 8px 12px; }
.lgs-rail row { margin: 1px 0; padding: 0; border-radius: 11px; }
.lgs-rail row:selected {
    background-color: alpha(@accent_bg_color, 0.17);
    color: @window_fg_color;
    box-shadow: none;
    font-weight: 600;
}
.lgs-tile { color: white; border-radius: 7px; padding: 4px; }
.lgs-blue { background-color: #1876df; }
.lgs-teal { background-color: #008b82; }
.lgs-violet { background-color: #7856d2; }
.lgs-orange { background-color: #cd5e19; }
.lgs-slate { background-color: #606e82; }
.lgs-content .boxed-list { border-radius: 16px; }
.lgs-search-box { padding: 8px; }
.lgs-search-box row { border-radius: 10px; padding: 8px; }
.lgs-content .lgs-found { background-color: alpha(@accent_bg_color, 0.16); }

.lgs-swatch {
    min-width: 23px;
    min-height: 23px;
    border-radius: 50%;
    box-shadow: inset 0 1px 2px alpha(white, 0.36), inset 0 -1px 2px alpha(black, 0.13);
}
.ios27-clear { background-image: linear-gradient(145deg, #d3f5ff, #77adf6 55%, #7376c8); }
.aurora-prism { background-image: linear-gradient(145deg, #59ffde, #7175fa 58%, #e488f6); }
.ubuntu-yaru-amber { background-image: linear-gradient(145deg, #ffc985, #e75d29 58%, #7c2566); }
.frost-office { background-image: linear-gradient(145deg, #ffffff, #d3ddeb 60%, #9caebd); }
.cyber-night { background-image: linear-gradient(145deg, #9090fc, #393573 54%, #17172a); }
.ultra-eco { background-image: linear-gradient(145deg, #d4ffb8, #46c69c 57%, #217d89); }
.lgs-preview-dock {
    background-color: transparent;
}
.lgs-preview-frame {
    border-radius: 18px;
    border: none;
}
.lgs-preset-card {
    border-radius: 16px;
    padding: 13px 14px;
    border: 1px solid transparent;
    background-color: alpha(@card_bg_color, 0.92);
}
.lgs-preset-card:hover {
    background-color: mix(@card_bg_color, @accent_bg_color, 0.08);
}
.lgs-preset-active {
    border: 1px solid alpha(@accent_color, 0.68);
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
.lgs-value-pill {
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    color: @accent_color;
}
.lgs-nav-section {
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.04em;
    opacity: 0.62;
    margin-top: 10px;
    margin-bottom: 2px;
    margin-left: 12px;
}
.lgs-tutorial-card {
    border-radius: 16px;
    padding: 12px 16px;
    border: 1px solid alpha(@accent_color, 0.42);
    background-color: alpha(@accent_bg_color, 0.10);
}
.lgs-tutorial-title {
    font-weight: 700;
    font-size: 14px;
}
"""

PRESET_NOVICE_HINTS = {
    'ios27-clear': '清透玻璃，适合日常使用',
    'aurora-prism': '悬浮顶栏，触碰时泛起蓝紫流光',
    'ubuntu-yaru-amber': '暖橙与深紫，搭配 Ubuntu 默认主题',
    'frost-office': '加深磨砂，适合长时间阅读',
    'cyber-night': '深色玻璃，边缘带棱镜光泽',
    'ultra-eco': '关闭动态折射，保留半透明描边',
}

GLOBAL_WEATHER_CITIES = [
    ('auto:device', '设备自动定位（系统 GeoClue2 · 非 IP · 推荐）'),
    ('', '智能自动定位（优先设备定位，不可用时回退 IP）'),
    ('auto:ip', '仅按网络 IP 自动定位'),
    ('Beijing', '北京 · Beijing'),
    ('Shanghai', '上海 · Shanghai'),
    ('Guangzhou', '广州 · Guangzhou'),
    ('Shenzhen', '深圳 · Shenzhen'),
    ('Hangzhou', '杭州 · Hangzhou'),
    ('Chengdu', '成都 · Chengdu'),
    ('Wuhan', '武汉 · Wuhan'),
    ('Nanjing', '南京 · Nanjing'),
    ("Xi'an", "西安 · Xi'an"),
    ('Chongqing', '重庆 · Chongqing'),
    ('Hong Kong', '香港 · Hong Kong'),
    ('Taipei', '台北 · Taipei'),
    ('Tokyo', '东京 · Tokyo'),
    ('Osaka', '大阪 · Osaka'),
    ('Seoul', '首尔 · Seoul'),
    ('Singapore', '新加坡 · Singapore'),
    ('Bangkok', '曼谷 · Bangkok'),
    ('London', '伦敦 · London'),
    ('Paris', '巴黎 · Paris'),
    ('Berlin', '柏林 · Berlin'),
    ('Zurich', '苏黎世 · Zurich'),
    ('Amsterdam', '阿姆斯特丹 · Amsterdam'),
    ('Madrid', '马德里 · Madrid'),
    ('Rome', '罗马 · Rome'),
    ('Moscow', '莫斯科 · Moscow'),
    ('Dubai', '迪拜 · Dubai'),
    ('New York', '纽约 · New York'),
    ('San Francisco', '旧金山 · San Francisco'),
    ('Los Angeles', '洛杉矶 · Los Angeles'),
    ('Seattle', '西雅图 · Seattle'),
    ('Chicago', '芝加哥 · Chicago'),
    ('Toronto', '多伦多 · Toronto'),
    ('Vancouver', '温哥华 · Vancouver'),
    ('Sydney', '悉尼 · Sydney'),
    ('Melbourne', '墨尔本 · Melbourne'),
    ('Auckland', '奥克兰 · Auckland'),
    ('__custom__', '自定义全球任意城市 / 经纬度…'),
]


def format_slider_value(val: float, is_int: bool, digits: int, as_percent: bool, unit: str) -> str:
    if as_percent:
        return f'{round(val * 100)}%'
    num = f'{int(round(val))}' if is_int else f'{val:.{digits}f}'
    if unit == '°':
        return f'{num}°'
    return f'{num} {unit}' if unit else num


def values_match(cur, default, is_int: bool) -> bool:
    if cur is None or default is None:
        return True
    if is_int:
        return int(round(cur)) == int(round(default))
    return abs(float(cur) - float(default)) < 1e-4


class LiquidGlassWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title='Liquid Shell · 液态玻璃与灵动岛')
        self.set_default_size(1040, 840)
        self.set_size_request(580, 480)

        self.bridge = SettingsBridge()
        self._syncing_ui = False
        self._slider_handlers = []
        self._combo_bindings = []
        self._color_bindings = []
        self._preset_cards = {}
        self._tutorial_revealers = []
        self._tutorial_done = set()
        self._nav_rows = {}
        self._indexed_rows = []
        self._preview_pages = {}
        self._found = None
        self._jump_id = 0
        self._rules_dirty = True

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar)

        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        # Left header: collapse/expand persistent live preview
        self._preview_toggle = Gtk.ToggleButton(active=True, valign=Gtk.Align.CENTER)
        toggle_box = Gtk.Box(spacing=6)
        toggle_box.append(Gtk.Image.new_from_icon_name('view-reveal-symbolic'))
        toggle_box.append(Gtk.Label(label='预览'))
        self._preview_toggle.set_child(toggle_box)
        self._preview_toggle.set_tooltip_text('展开或收起顶部的实时交互预览画布')
        self._install_search(header)
        header.pack_start(self._preview_toggle)

        self._tutorial_toggle = Gtk.ToggleButton(valign=Gtk.Align.CENTER)
        tut_box = Gtk.Box(spacing=5)
        tut_box.append(Gtk.Image.new_from_icon_name('help-contents-symbolic'))
        self._tutorial_toggle.update_property([Gtk.AccessibleProperty.LABEL], ['教学模式'])
        self._tutorial_toggle.set_child(tut_box)
        self._tutorial_toggle.set_tooltip_text('开启后在每个设置页显示操作教学与一键试用向导')
        self.bridge.settings.bind('tutorial-mode', self._tutorial_toggle, 'active', Gio.SettingsBindFlags.DEFAULT)
        header.pack_start(self._tutorial_toggle)

        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                                hhomogeneous=False, vhomogeneous=False)
        self._stack.add_css_class('lgs-content')
        navigation = Gtk.DropDown.new_from_strings(PAGE_LABELS)
        navigation.set_enable_search(True)
        self._headline = Adw.WindowTitle(title=PAGE_LABELS[0])
        heading = Gtk.Box()
        heading.append(self._headline)
        heading.append(navigation)
        header.set_title_widget(heading)

        # Right header: Test island + Test notification + Master switch
        island_test_btn = Gtk.Button(icon_name='media-playback-start-symbolic')
        island_test_btn.set_tooltip_text('在桌面顶栏推送一条 10 秒液态玻璃灵动岛演示活动')
        island_test_btn.connect('clicked', self._on_test_island)
        header.pack_end(island_test_btn)

        notif_btn = Gtk.Button(icon_name='preferences-system-notifications-symbolic')
        notif_btn.set_tooltip_text('在桌面右上角弹出一条通知，体验真实液态玻璃悬浮与点击效果')
        notif_btn.connect('clicked', self._on_test_notification)
        header.pack_end(notif_btn)

        self._master_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._master_switch.set_tooltip_text('总开关：随时开启或暂停全部液态玻璃效果')
        self.bridge.settings.bind('enabled', self._master_switch, 'active', Gio.SettingsBindFlags.DEFAULT)
        header.pack_end(self._master_switch)

        # Persistent collapsible preview dock above tabs
        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._preview_revealer = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
            reveal_child=True,
        )
        self._preview_toggle.bind_property(
            'active', self._preview_revealer, 'reveal-child',
            GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE,
        )

        preview_dock = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=['lgs-preview-dock'])
        preview_dock.set_margin_top(10)
        preview_dock.set_margin_bottom(10)
        preview_dock.set_margin_start(18)
        preview_dock.set_margin_end(18)

        preview_clamp = Adw.Clamp(maximum_size=880, tightening_threshold=640)
        preview_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        frame = Gtk.Frame(css_classes=['lgs-preview-frame'])
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        self._preview = LiquidGlassPreviewWidget()
        self._style_manager = Adw.StyleManager.get_default()
        self._theme_id = self._style_manager.connect('notify::dark', lambda *_: self._preview.queue_draw())
        self._preview.set_content_height(210)
        frame.set_child(self._preview)
        preview_inner.append(frame)

        hint_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint_lbl = Gtk.Label(
            label='点击胶囊展开，悬停试用玻璃效果',
            xalign=0,
            hexpand=True,
            wrap=True,
            css_classes=['dim-label', 'caption'],
        )
        hint_bar.append(hint_lbl)
        preview_mode_box = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER, css_classes=['linked'])
        btn_auto = Gtk.ToggleButton(label='系统', active=True)
        btn_day = Gtk.ToggleButton(label='白天', group=btn_auto)
        btn_night = Gtk.ToggleButton(label='晚上', group=btn_auto)
        btn_auto.connect('toggled', lambda b: self._preview.set_preview_dark(None) if b.get_active() else None)
        btn_day.connect('toggled', lambda b: self._preview.set_preview_dark(False) if b.get_active() else None)
        btn_night.connect('toggled', lambda b: self._preview.set_preview_dark(True) if b.get_active() else None)
        for b in (btn_auto, btn_day, btn_night):
            b.add_css_class('caption')
            preview_mode_box.append(b)
        hint_bar.append(preview_mode_box)
        preview_inner.append(hint_bar)
        preview_clamp.set_child(preview_inner)
        preview_dock.append(preview_clamp)
        self._preview_revealer.set_child(preview_dock)

        self._stack.set_vexpand(True)
        content_box.append(self._preview_revealer)

        content_box.append(self._stack)
        layout = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        content_box.set_hexpand(True)
        layout.append(content_box)
        toolbar.set_content(layout)

        # Build pages
        self._build_quickstart_page()
        self._build_tutorial_page()
        self._build_island_page()
        self._build_modules_page()
        self._build_appearance_page()
        self._build_surfaces_page()
        self._build_power_page()
        self._agent_center = None
        self._integration_center = None
        self._lazy_pages = {}
        for name, title, icon in [('integrations','应用联动','applications-system-symbolic'),('agents','智能体','system-users-symbolic'),('about','软件更新','software-update-available-symbolic')]:
            holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self._lazy_pages[name] = holder
            self._stack.add_titled(self._wrap_page(holder), name, title).set_icon_name(icon)

        sidebar_scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_width=True,
        )
        sidebar_scroll.set_size_request(210, -1)
        sidebar_scroll.add_css_class('lgs-rail')
        sidebar = Gtk.ListBox()
        sidebar.add_css_class('navigation-sidebar')
        sidebar_scroll.set_child(sidebar)
        nav_index = 0
        for color, (sec_title, sec_items) in zip(
                ('blue', 'violet', 'teal', 'orange', 'slate'), NAV_GROUPS):
            sec_row = Gtk.ListBoxRow(selectable=False, activatable=False)
            sec_lbl = Gtk.Label(label=sec_title, xalign=0, css_classes=['lgs-nav-section'])
            sec_row.set_child(sec_lbl)
            sidebar.append(sec_row)
            for page_name, label, icon_name in sec_items:
                row = Gtk.ListBoxRow()
                row._nav_index = nav_index
                row._page_name = page_name
                rbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                rbox.set_margin_start(10)
                rbox.set_margin_end(16)
                rbox.set_margin_top(6)
                rbox.set_margin_bottom(6)
                icon = Gtk.Image.new_from_icon_name(icon_name)
                icon.set_pixel_size(16)
                icon.add_css_class('lgs-tile')
                icon.add_css_class('lgs-' + color)
                rbox.append(icon)
                rbox.append(Gtk.Label(label=label, xalign=0))
                row.set_child(rbox)
                sidebar.append(row)
                self._nav_rows[page_name] = row
                nav_index += 1

        self._navigation = navigation
        self._sidebar = sidebar
        sidebar.select_row(self._nav_rows['quickstart'])
        sidebar.connect('row-selected', lambda _, row: navigation.set_selected(row._nav_index) if (row and hasattr(row, '_nav_index')) else None)
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 920px'))
        breakpoint.add_setter(sidebar_scroll, 'visible', False)
        breakpoint.add_setter(navigation, 'visible', True)
        breakpoint.add_setter(self._headline, 'visible', False)
        breakpoint.add_setter(toggle_box.get_last_child(), 'visible', False)
        navigation.set_visible(False)
        self.add_breakpoint(breakpoint)
        layout.prepend(sidebar_scroll)
        def navigate(widget, *_args):
            index = widget.get_selected()
            if index >= len(PAGE_NAMES):
                return
            page_name = PAGE_NAMES[index]
            if page_name in self._nav_rows:
                sidebar.select_row(self._nav_rows[page_name])
            self._clear_jump()
            old = self._stack.get_visible_child_name()
            self._preview_pages[old] = self._preview_toggle.get_active()
            self._headline.set_title(PAGE_LABELS[index])
            self._stack.set_visible_child_name(page_name)
            default = page_name in ('quickstart','appearance','surfaces','island') and self.get_height() >= 720
            self._preview_toggle.set_active(self._preview_pages.get(page_name, default))
        navigation.connect('notify::selected', navigate)
        self._stack.connect('notify::visible-child-name', self._on_agent_page_changed)
        self._telemetry_busy = self._closing = False
        self._cached_power = {}
        self._cached_extensions = {}
        self._refresh_id = 0

        self.bridge.settings.connect('changed', self._on_settings_changed)
        self._refresh_all_ui()
        self.connect('map', self._first_map)

        self._telemetry_timer_id = 0
        self._on_agent_page_changed()
        self.connect('close-request', self._on_close_request)

    def _first_map(self, *_):
        if 0 < self.get_height() < 720 and 'quickstart' not in self._preview_pages:
            self._preview_toggle.set_active(False)

    def _install_search(self, header):
        button = self._search_button = Gtk.MenuButton(icon_name='system-search-symbolic')
        button.set_tooltip_text('搜索设置 · Ctrl+F')
        pop = Gtk.Popover(has_arrow=False)
        button.set_popover(pop)
        header.pack_start(button)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=['lgs-search-box'])
        box.set_size_request(330, -1)
        pop.set_child(box)
        entry = self._search = Gtk.SearchEntry(placeholder_text='搜索设置或功能')
        results = self._results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        results.set_placeholder(Gtk.Label(label='没有匹配的设置', css_classes=['dim-label']))
        box.append(entry)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    propagate_natural_height=True, max_content_height=290)
        scroll.set_child(results)
        box.append(scroll)
        def on_open(*_):
            self._fill_results()
            entry.grab_focus()
        pop.connect('show', on_open)
        entry.connect('search-changed', self._fill_results)
        entry.connect('stop-search', lambda *_: button.popdown())
        entry.connect('activate', self._first_result)
        results.connect('row-activated', self._jump)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self._search_key)
        self.add_controller(keys)

    def _search_key(self, _controller, key, _code, state):
        if key in (Gdk.KEY_f, Gdk.KEY_F) and state & Gdk.ModifierType.CONTROL_MASK:
            self._search_button.popup()
            self._search.grab_focus()
            return True
        return False

    def _matches(self):
        words = self._search.get_text().casefold().split()
        pages = []
        for name, label, icon in NAV_ITEMS:
            if all(w in (label + ' ' + SEARCH_ALIASES.get(name, '')).casefold() for w in words):
                pages.append((name, label, icon, None))
        if not words:
            yield from pages
            return
        for row in self._indexed_rows:
            title = row.get_title()
            if not all(w in title.casefold() for w in words):
                continue
            for name, label, icon in NAV_ITEMS:
                if row.is_ancestor(self._stack.get_child_by_name(name)):
                    yield name, title, icon, row
                    break
        yield from pages

    def _fill_results(self, *_):
        while child := self._results.get_row_at_index(0):
            self._results.remove(child)
        for name, label, icon, target in self._matches():
            result = Gtk.ListBoxRow()
            result.destination = (name, target)
            line = Gtk.Box(spacing=10)
            line.append(Gtk.Image.new_from_icon_name(icon))
            line.append(Gtk.Label(label=label, xalign=0, hexpand=True,
                                  ellipsize=Pango.EllipsizeMode.END, max_width_chars=25))
            if target is not None:
                line.append(Gtk.Label(label=PAGE_LABELS[PAGE_NAMES.index(name)],
                                      css_classes=['caption', 'dim-label']))
            result.set_child(line)
            self._results.append(result)

    def _first_result(self, *_):
        self._fill_results()
        self._jump(self._results, self._results.get_row_at_index(0))

    def _clear_jump(self):
        if self._jump_id:
            GLib.source_remove(self._jump_id)
            self._jump_id = 0
        if self._found is not None:
            self._found.remove_css_class('lgs-found')
            self._found = None
        return GLib.SOURCE_REMOVE

    def _jump(self, _list, result):
        if not hasattr(result, 'destination'):
            return
        self._search_button.popdown()
        self._focus_setting(*result.destination)

    def _focus_setting(self, name, row):
        self._clear_jump()
        self._navigate_to(name)
        if row is None:
            self._stack.get_visible_child().get_vadjustment().set_value(0)
            return
        parent = row.get_parent()
        while parent:
            if isinstance(parent, Adw.ExpanderRow):
                parent.set_expanded(True)
            parent = parent.get_parent()
        self._found = row
        row.add_css_class('lgs-found')
        def scroll():
            page = self._stack.get_visible_child()
            ok, bounds = row.compute_bounds(page)
            if ok:
                adj = page.get_vadjustment()
                adj.set_value(adj.get_value() + bounds.get_y() - 24)
            self._jump_id = GLib.timeout_add(1800, self._clear_jump)
            return GLib.SOURCE_REMOVE
        self._jump_id = GLib.timeout_add(260, scroll)

    def _on_close_request(self, _win):
        self._clear_jump()
        self._closing = True
        if self._theme_id:
            self._style_manager.disconnect(self._theme_id)
            self._theme_id = 0
        if self._integration_center is not None:
            self._integration_center.set_active(False)
        if self._refresh_id:
            GLib.source_remove(self._refresh_id)
            self._refresh_id = 0
        if getattr(self, '_telemetry_timer_id', 0):
            GLib.source_remove(self._telemetry_timer_id)
            self._telemetry_timer_id = 0
        return False

    def _on_telemetry_tick(self):
        if self.is_visible() and self._stack.get_visible_child_name() in ('quickstart','power'):
            self._refresh_telemetry(scan=False)
        return True

    def _on_agent_page_changed(self, *_args):
        page = self._stack.get_visible_child_name()
        if page == 'notifications' and self._rules_dirty:
            self._rebuild_island_app_rules_list()
        if page in ('quickstart', 'power'):
            if not self._telemetry_timer_id:
                self._telemetry_timer_id = GLib.timeout_add_seconds(5, self._on_telemetry_tick)
            self._refresh_telemetry()
        elif self._telemetry_timer_id:
            GLib.source_remove(self._telemetry_timer_id)
            self._telemetry_timer_id = 0
        if page in self._lazy_pages:
            holder = self._lazy_pages.pop(page)
            if page == 'agents':
                self._agent_center = AgentCenter(self._show_toast)
                holder.append(self._agent_center)
            elif page == 'integrations':
                from integration_center import IntegrationCenter
                self._integration_center = IntegrationCenter(self.bridge.settings,self._show_toast)
                holder.append(self._integration_center)
            else:
                self._updates = MaintenancePage(self._show_toast)
                holder.append(self._updates)
        if self._integration_center is not None:
            self._integration_center.set_active(page == 'integrations')
        if page == 'agents':
            self._agent_center.refresh()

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

    def _attach_row(self, container, row: Gtk.Widget):
        self._indexed_rows.append(row)
        if isinstance(container, Adw.ExpanderRow):
            container.add_row(row)
        else:
            container.add(row)

    def _add_switch_row(self, container, key: str, title: str, subtitle: str):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        self.bridge.settings.bind(key, row, 'active', Gio.SettingsBindFlags.DEFAULT)
        self._attach_row(container, row)
        return row

    def _add_slider_row(
        self,
        container,
        key: str,
        title: str,
        subtitle: str,
        vmin: float,
        vmax: float,
        step: float,
        digits: int = 2,
        is_int: bool = False,
        mark_custom: bool = True,
        as_percent: bool = False,
        unit: str = '',
        recommend: str = '',
    ):
        full_subtitle = f'{subtitle} · 推荐：{recommend}' if recommend else subtitle
        row = Adw.ActionRow(title=title, subtitle=full_subtitle)
        default_val = self.bridge.get_default_value(key)

        adj = Gtk.Adjustment(lower=vmin, upper=vmax, step_increment=step, page_increment=step * 5)
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_size_request(130, -1)
        scale.set_draw_value(False)
        scale.set_valign(Gtk.Align.CENTER)
        if default_val is not None:
            scale.add_mark(float(default_val), Gtk.PositionType.BOTTOM, None)

        val_label = Gtk.Label(width_chars=7, xalign=1.0, valign=Gtk.Align.CENTER, css_classes=['lgs-value-pill'])

        reset_btn = Gtk.Button(
            icon_name='edit-undo-symbolic',
            valign=Gtk.Align.CENTER,
            css_classes=['flat', 'circular'],
        )
        default_text = (
            format_slider_value(float(default_val), is_int, digits, as_percent, unit)
            if default_val is not None else '默认'
        )
        reset_btn.set_tooltip_text(f'恢复默认值（{default_text}）')
        reset_btn.connect('clicked', lambda _b: self.bridge.reset_key(key, mark_custom=mark_custom))

        def on_val_changed(sc):
            val = int(round(sc.get_value())) if is_int else float(round(sc.get_value(), digits))
            val_label.set_label(format_slider_value(float(val), is_int, digits, as_percent, unit))
            reset_btn.set_sensitive(not values_match(val, default_val, is_int))
            if self._syncing_ui:
                return
            self.bridge.set_value(key, val, mark_custom=mark_custom)

        scale.connect('value-changed', on_val_changed)

        suffix_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        suffix_box.append(val_label)
        suffix_box.append(scale)
        suffix_box.append(reset_btn)
        row.add_suffix(suffix_box)
        self._attach_row(container, row)
        self._slider_handlers.append((key, scale, val_label, reset_btn, default_val, is_int, digits, as_percent, unit))
        return row

    def _add_combo_row(
        self,
        container,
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
        self._attach_row(container, row)
        self._combo_bindings.append((key, row, options))
        return row

    def _add_color_row(
        self,
        container,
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
        self._attach_row(container, row)
        self._color_bindings.append((key, btn))
        return row

    def _navigate_to(self, page_name: str):
        if page_name in PAGE_NAMES:
            idx = PAGE_NAMES.index(page_name)
            self._navigation.set_selected(idx)
            self._stack.set_visible_child_name(page_name)

    def _make_tutorial_banner(self, title: str, tips: list[str], action_label: str = '', action_cb=None) -> Gtk.Revealer:
        rev = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
            reveal_child=bool(self.bridge.settings.get_boolean('tutorial-mode')),
        )
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=['lgs-tutorial-card'])
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        icon = Gtk.Image.new_from_icon_name('dialog-information-symbolic')
        top.append(icon)
        ttl = Gtk.Label(label=f'教学指引 · {title}', xalign=0, hexpand=True, css_classes=['lgs-tutorial-title'])
        top.append(ttl)
        if action_label and action_cb:
            btn = Gtk.Button(label=action_label, css_classes=['suggested-action', 'pill'])
            btn.connect('clicked', lambda _b: action_cb())
            top.append(btn)
        close_tut = Gtk.Button(label='关闭教学模式', css_classes=['flat', 'caption'])
        close_tut.connect('clicked', lambda _b: self.bridge.set_value('tutorial-mode', False))
        top.append(close_tut)
        card.append(top)

        for tip in tips:
            lbl = Gtk.Label(label=f'• {tip}', xalign=0, wrap=True, css_classes=['caption'])
            card.append(lbl)
        rev.set_child(card)
        self._tutorial_revealers.append(rev)
        return rev

    # ---------------- Page 1: Quick Start ----------------
    def _build_quickstart_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(self._make_tutorial_banner(
            '概览与预设',
            [
                '左侧边栏已按功能分为「上手与引导 / 视觉与配色 / 灵动岛与日常 / 文件与跨设备 / 性能与系统」五大类。',
                '先选一张预设卡片套用整套风格；若觉得黑底看不清字，可点下面「一键变清晰」或去「昼夜配色与质感」独立调整。',
            ],
            '进入新手教学向导',
            lambda: self._navigate_to('tutorial'),
        ))

        preset_group = Adw.PreferencesGroup(
            title='选择外观',
            description='选择后立即生效，可在「昼夜配色与质感」微调。',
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
            title_lbl = Gtk.Label(label=preset['name'], xalign=0, hexpand=True, wrap=True)
            title_lbl.add_css_class('heading')
            badge_lbl = Gtk.Label(label=preset.get('badge', ''), css_classes=['lgs-badge'], valign=Gtk.Align.START)
            swatch = Gtk.Box(valign=Gtk.Align.CENTER, css_classes=['lgs-swatch', pid])
            top_row.append(swatch)
            top_row.append(title_lbl)
            top_row.append(badge_lbl)

            sub_lbl = Gtk.Label(
                label=PRESET_NOVICE_HINTS.get(pid, preset['subtitle']),
                xalign=0,
                wrap=True,
                css_classes=['dim-label', 'caption'],
            )
            vbox.append(top_row)
            vbox.append(sub_lbl)
            btn.set_child(vbox)
            flow.append(btn)
            self._preset_cards[pid] = btn

        preset_group.add(flow)
        box.append(preset_group)

        quick_group = Adw.PreferencesGroup(
            title='快捷调整',
        )
        quick_actions = [
            (
                '提高文字对比度',
                '自动提高磨砂模糊半径与底色遮罩浓度，文字立刻清晰',
                '一键变清晰',
                {'tint-strength': 0.34, 'blur-radius': 12},
                '已提高磨砂与遮罩浓度，菜单文字更清晰',
            ),
            (
                '轻柔极光',
                '触碰时播放一次蓝紫色流光',
                '开启轻柔极光',
                {'shimmer-style': 'aurora', 'shimmer-intensity': 0.55, 'shimmer-sweep-on-touch': True},
                '已开启极光双色触碰流光',
            ),
            (
                '降低渲染开销',
                '仅在触碰时渲染，底座保持静态',
                '一键省电',
                {'render-mode': 'touch-only', 'idle-dock-backdrop': 'static-glass', 'frost-noise': 0.0},
                '已切换为低功耗省电配置',
            ),
        ]
        for title, subtitle, btn_label, updates, toast_msg in quick_actions:
            row = Adw.ActionRow(title=title, subtitle=subtitle)
            btn = Gtk.Button(label=btn_label, valign=Gtk.Align.CENTER)
            btn.connect('clicked', self._on_quick_adjust, updates, toast_msg)
            row.add_suffix(btn)
            quick_group.add(row)
        box.append(quick_group)

        status_group = Adw.PreferencesGroup(title='运行状态')
        self._row_effective = Adw.ActionRow(title='渲染与供电状态', subtitle='检测中…')
        self._row_gpu = Adw.ActionRow(title='桌面扩展连接情况', subtitle='检测中…')
        status_group.add(self._row_effective)
        status_group.add(self._row_gpu)
        box.append(status_group)

        smart_group = Adw.PreferencesGroup(
            title='壁纸联动与配置备份',
            description='更换桌面壁纸才触发一次轻量取色；平时 0 占用',
        )
        self._add_switch_row(
            smart_group, 'wallpaper-adaptive-tint', '壁纸自动提取主色调',
            '换壁纸时自动计算适合当前壁纸的浅色/深色玻璃底色',
        )
        self._add_switch_row(
            smart_group, 'auto-day-night-preset', '跟随系统深浅色自动切昼夜预设',
            '日间浅色主题切「清透冰晶」，夜间深色主题自动切「深空黑曜棱镜」',
        )
        cfg_row = Adw.ActionRow(
            title='配置导入 / 导出（JSON）',
            subtitle='方便在新装 Ubuntu 或多台电脑之间快速同步整套液态桌面方案',
        )
        cfg_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        export_btn = Gtk.Button(label='导出配置')
        export_btn.connect('clicked', self._on_export_config)
        import_btn = Gtk.Button(label='导入配置')
        import_btn.connect('clicked', self._on_import_config)
        cfg_box.append(export_btn)
        cfg_box.append(import_btn)
        cfg_row.add_suffix(cfg_box)
        smart_group.add(cfg_row)
        box.append(smart_group)

        page = self._stack.add_titled(self._wrap_page(box), 'quickstart', '概览')
        page.set_icon_name('starred-symbolic')

    def _build_tutorial_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        header_group = Adw.PreferencesGroup(
            title='交互式新手教学向导',
            description='功能较多不知道从哪开始？按下面 5 步挨个体验一遍，1 分钟上手全部核心玩法',
        )
        mode_row = self._add_switch_row(
            header_group,
            'tutorial-mode',
            '在所有设置页开启「教学模式」引导卡片',
            '开启后每个页面顶部都会出现简明操作说明；熟悉后可随时关闭',
        )
        prog_row = Adw.ActionRow(title='学习进度', subtitle='点右侧按钮体验对应功能即可自动点亮完成状态')
        self._tut_progress_lbl = Gtk.Label(label='0 / 5 已体验', valign=Gtk.Align.CENTER, css_classes=['lgs-badge'])
        prog_row.add_suffix(self._tut_progress_lbl)
        header_group.add(prog_row)
        box.append(header_group)

        lessons_group = Adw.PreferencesGroup(title='5 项核心功能速通')
        lessons = [
            (
                'color',
                '1. 昼夜高对比度配色（解决黑底看不清字）',
                '分别为白天（浅色主题）与晚上（深色主题）设置玻璃底色和文字色，并在顶部画布一键切换昼夜预览。',
                '去调昼夜配色',
                lambda: self._navigate_to('appearance'),
            ),
            (
                'island',
                '2. 灵动岛手势与内置微工具',
                '点击顶栏正中胶囊可展开卡片；悬停滑动滚轮调音量/切歌；展开后下方小图标支持番茄钟、计算器、取色器、防息屏与天气。',
                '推送演示卡片',
                lambda: self._on_test_island(None),
            ),
            (
                'flow',
                '3. 屏幕边缘中转站 + 华为风格球形文件流转',
                '把文件/截图拖到屏幕右侧细条即可暂存；在文件上右键选「流转到设备…」，可拖动中心球或点击设备球通过 LocalSend 直传并看百分比进度。',
                '打开中转站试一试',
                self._launch_drop_hub,
            ),
            (
                'weather',
                '4. 设备真实位置天气（GeoClue2 · 非 IP 定位）',
                '开启系统位置服务后，天气模块通过设备 GeoClue2 读取真实坐标并匹配气象站，不再受代理或宽带 IP 误判影响。',
                '去设置设备定位',
                lambda: self._navigate_to('weather'),
            ),
            (
                'power',
                '5. 验证码一键复制与「触碰即渲」零功耗模式',
                '来短信验证码自动提炼高亮按钮；平时桌面保持静态 0 GPU 占用，仅鼠标触碰或弹窗打开时激活液态玻璃。',
                '查看省电与通知',
                lambda: self._navigate_to('notifications'),
            ),
        ]

        def mark_done(lid: str, badge: Gtk.Label, cb):
            self._tutorial_done.add(lid)
            badge.set_text('已体验 ✓')
            self._tut_progress_lbl.set_text(f'{len(self._tutorial_done)} / {len(lessons)} 已体验')
            cb()

        for lid, title, sub, btn_lbl, cb in lessons:
            row = Adw.ActionRow(title=title, subtitle=sub)
            badge = Gtk.Label(label='未体验', valign=Gtk.Align.CENTER, css_classes=['dim-label', 'caption'])
            go_btn = Gtk.Button(label=btn_lbl, valign=Gtk.Align.CENTER)
            go_btn.connect('clicked', lambda _b, i=lid, bd=badge, f=cb: mark_done(i, bd, f))
            sbox = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
            sbox.append(badge)
            sbox.append(go_btn)
            row.add_suffix(sbox)
            lessons_group.add(row)
        box.append(lessons_group)

        page = self._stack.add_titled(self._wrap_page(box), 'tutorial', '新手教学向导')
        page.set_icon_name('help-contents-symbolic')

    # ---------------- Page 2: Dynamic Island ----------------
    def _build_island_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(self._make_tutorial_banner(
            '灵动岛操作技巧',
            [
                '左键点击顶栏胶囊可展开详情/控制卡，中键点击可暂停/恢复音乐，鼠标在胶囊上滚轮可调音量或切歌。',
                '展开后下方一排小图标就是「微工具条」：依次是番茄专注、极速计算器、草稿/PinPlan、取色、防息屏、夜间护眼、设备连接、混音、天气。',
            ],
            '在顶栏推一条演示卡片',
            lambda: self._on_test_island(None),
        ))

        g_main = Adw.PreferencesGroup(
            title='灵动岛',
        )
        self._add_switch_row(
            g_main, 'island-enabled', '启用灵动岛',
            '关闭后恢复顶栏时钟和系统通知',
        )
        self._row_island_status = Adw.ActionRow(title='灵动岛运行状态', subtitle='检测中…')
        demo_btn = Gtk.Button(label='发送演示卡片', valign=Gtk.Align.CENTER)
        demo_btn.connect('clicked', self._on_test_island)
        self._row_island_status.add_suffix(demo_btn)
        g_main.add(self._row_island_status)

        self._row_island_pos = self._add_combo_row(
            g_main,
            'island-position',
            '顶栏显示位置',
            '默认在屏幕正上方居中显示，也可停靠时钟两侧或顶栏左右',
            [
                ('center', '居中'),
                ('center-left', '时钟左侧'),
                ('center-right', '时钟右侧'),
                ('left', '顶栏左侧'),
                ('right', '顶栏右侧'),
            ],
        )
        self._row_island_clock = self._add_combo_row(
            g_main,
            'island-clock-mode',
            '时钟自动让位策略',
            '灵动岛居中显示时如何安置原本正中的系统日期时间',
            [
                ('auto', '有活动时移至右侧'),
                ('always', '始终移至右侧'),
                ('keep-center', '保留居中'),
            ],
        )
        self._row_island_width = self._add_slider_row(
            g_main, 'island-compact-max-width', '胶囊宽度',
            '保持宽度，长标题在胶囊内滚动',
            160, 480, 10, is_int=True, unit='px', mark_custom=False, recommend='260 ~ 320 px',
        )
        self._add_combo_row(g_main, 'island-overlay-monitor', '展开卡片显示器',
            '顶栏胶囊保持原位，卡片打开后固定到所选屏幕，关闭后重新判断',
            [['primary','主显示器'],['pointer','鼠标所在屏幕'],['focus','当前窗口所在屏幕']])
        box.append(g_main)

        motion = Adw.PreferencesGroup(title='操作与动效')
        self._add_combo_row(motion, 'island-expand-trigger', '通知展开方式', '悬浮展开不抢占桌面输入，点击模式保留原行为', [['hover','鼠标悬浮'],['click','鼠标点击']])
        self._motion_row = self._add_combo_row(motion, 'island-animation-style', '过渡动画', '中转站跟随淡入淡出或无动画，其余样式沿屏幕边缘滑入', [['spring','弹性展开'],['fluid','胶囊舒展'],['smooth','平滑伸缩'],['fade','柔和渐变'],['none','无动画']])
        self._add_slider_row(motion, 'island-animation-duration-ms', '展开动画时长',
            '使用系统减少动态效果设置时自动关闭动画', 150, 600, 50, is_int=True, unit='ms', mark_custom=False)
        self._row_panel_dbl = self._add_combo_row(
            motion,
            'panel-double-click-action',
            '顶栏空白处双击快捷动作',
            '双击顶部状态栏空白区域时执行的系统快捷操作',
            [
                ('none', '无动作（默认）'),
                ('toggle-island', '展开 / 收起灵动岛堆叠卡片'),
                ('toggle-desktop', '显示桌面 / 恢复当前工作区窗口'),
                ('lock', '立即锁定屏幕'),
            ],
        )
        self._row_island_wheel = self._add_combo_row(
            motion,
            'island-pill-wheel-action',
            '悬停时滚动',
            '鼠标悬停在顶栏小胶囊上滑动滚轮时的快捷动作',
            [
                ('volume', '调节音量'),
                ('track', '切换曲目'),
                ('activity', '切换活动卡片'),
                ('none', '关闭滚轮手势'),
            ],
        )
        self._add_switch_row(motion, 'reduce-motion', '减弱动效', '跳过灵动岛、中转站与设置切页的过渡动画')
        box.append(motion)

        idle = Adw.PreferencesGroup(title='待机显示')
        self._add_combo_row(idle, 'island-idle-style', '待机样式', '不影响现有通知、媒体及硬件活动', [['whale','鲸游'],['weather','彩色天气'],['signature','个性签名'],['wave','呼吸律动'],['minimal','极简'],['hidden','隐藏（原行为）']])
        signature_row = Adw.ActionRow(title='个性签名', subtitle='最多显示 120 字符；仅签名模式生效')
        signature_entry = Gtk.Entry(text=self.bridge.settings.get_string('island-signature-text'), max_length=120, valign=Gtk.Align.CENTER)
        signature_entry.connect('changed', lambda entry: self.bridge.set_value('island-signature-text', entry.get_text(), mark_custom=False))
        signature_row.add_suffix(signature_entry)
        self._attach_row(idle, signature_row)
        self._add_color_row(idle, 'island-signature-color', '签名颜色', '自定义签名文字颜色', mark_custom=False)
        self._add_switch_row(idle, 'island-signature-bold', '签名粗体', '仅签名模式生效')
        self._add_slider_row(idle, 'island-whale-period-sec', '鲸游周期', '越长游动越慢，开启自动化后电池供电时降为 5 次/秒', 30, 90, 2, is_int=True, unit='秒', mark_custom=False)
        box.append(idle)

        g_style = Adw.PreferencesGroup(
            title='尺寸、歌词滚动与弹窗微调',
            description='常规尺寸默认已适配好，需要微调宽度、字号或动画时再展开即可',
        )
        style_exp = Adw.ExpanderRow(
            title='胶囊宽高、字号与通知停留时长（进阶）',
            subtitle='展开可微调顶栏胶囊长宽、字号以及弹窗卡片大小',
            expanded=False,
        )
        self._add_slider_row(
            style_exp, 'island-pill-height', '胶囊固定高度',
            '调节顶栏小胶囊纵向粗细',
            22, 40, 1, is_int=True, unit='px', mark_custom=False, recommend='28 ~ 32 px',
        )
        self._add_slider_row(
            style_exp, 'island-pill-font-size', '胶囊字体大小',
            '控制胶囊内歌词与活动标题字号',
            11, 20, 1, is_int=True, unit='px', mark_custom=False, recommend='14 ~ 16 px',
        )
        self._add_switch_row(
            style_exp, 'island-lyric-marquee', '超长歌词 / 标题在胶囊内平滑滚动',
            '开启后胶囊宽度固定，较长歌词将在内部流畅横向滚动播放',
        )
        self._add_slider_row(
            style_exp, 'island-card-width', '通知与展开弹窗宽度',
            '加宽卡片，完整显示通知正文与按钮',
            360, 820, 20, is_int=True, unit='px', mark_custom=False, recommend='600 ~ 680 px',
        )
        self._add_slider_row(
            style_exp, 'island-card-height', '单张卡片高度',
            '统一通知、播控、工具卡片高度，正文两行展示更清晰',
            64, 160, 4, is_int=True, unit='px', mark_custom=False, recommend='96 ~ 112 px',
        )
        self._add_slider_row(
            style_exp, 'island-card-font-size', '弹窗卡片字体大小',
            '同时放大卡片标题、通知正文与标签按钮文字',
            12, 26, 1, is_int=True, unit='px', mark_custom=False, recommend='16 ~ 20 px',
        )
        self._add_slider_row(
            style_exp, 'island-toast-duration-sec', '新通知自动弹出停留时长',
            '来新通知时自动弹出展示几秒后平滑收起为小胶囊',
            2, 12, 1, is_int=True, unit='秒', mark_custom=False, recommend='3 ~ 5 秒',
        )
        g_style.add(style_exp)
        box.append(g_style)

        g_sources = Adw.PreferencesGroup(
            title='活动来源',
            description='支持通用媒体播放控制与任意桌面应用的开放 Live Activity 接口',
        )
        self._row_island_mpris = self._add_switch_row(
            g_sources, 'island-enable-mpris', '通用媒体播放器（MPRIS）',
            '自动接入流光音乐、浏览器、Spotify、VLC 等任何媒体播放器（开箱即用）',
        )
        self._row_island_notifs = self._add_switch_row(
            g_sources, 'island-enable-notifications', '接管系统通知到灵动岛',
            '系统通知到来时在灵动岛短暂浮现，并可在展开卡片内打开应用、操作或关闭',
        )
        self._row_island_suppress_banner = self._add_switch_row(
            g_sources, 'island-suppress-system-banner', '隐藏原生顶部居中通知横幅',
            '推荐开启：仅隐藏顶部视觉横幅，不阻断 D-Bus 通知总线，完全兼容飞书手表通知助手等监听工具',
        )
        self._row_island_dbus = self._add_switch_row(
            g_sources, 'island-enable-dbus-api', '开放活动接口（D-Bus: io.github.lbg2002.LiquidShell.Island）',
            '允许流光音乐推送实时歌词与强调色，或由 Quick Chat 等工具推送系统活动卡片',
        )
        box.append(g_sources)

        g_look = Adw.PreferencesGroup(
            title='视觉质感与省电协同',
            description='收起态始终采用静态玻璃零着色器开销；仅展开大岛时按需唤醒光学层',
        )
        self._row_island_pill_glow = self._add_switch_row(
            g_look, 'island-pill-glow', '播放时胶囊彩光渐变背景（低功耗）',
            '随当前歌曲/活动主题色显示柔和边缘彩光，无常驻动画唤醒',
        )
        self._row_island_card_style = self._add_combo_row(
            g_look,
            'island-card-style',
            '通知与卡片背景样式',
            '默认由灵动岛内置液态玻璃引擎独立渲染，无需依赖其他扩展；可切换为半透明磨砂 CSS 底色',
            [
                ('liquid-glass', '原生液态玻璃折射（默认 · 独立内置）'),
                ('frosted-css', '半透明磨砂 CSS 底色（超低功耗）'),
            ],
        )
        self._row_island_refract = self._add_switch_row(
            g_look, 'island-glass-refraction', '展开卡片启用实时液态折射与模糊',
            '受电源/低电量模式自动管理；切为纯 CSS 省电模式时自动关闭着色器',
        )
        self._row_island_accent = self._add_switch_row(
            g_look, 'island-follow-accent', '跟随当前歌曲/应用强调色',
            '用封面主题色点亮胶囊状态点、歌词高亮与播放主按钮',
        )
        box.append(g_look)

        notifications = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        notifications.append(self._make_tutorial_banner(
            '通知聚合与验证码',
            [
                '微信/QQ/浏览器等消息到来时会自动提取 4~8 位验证码并生成复制按钮。',
                '下方应用规则可设置单个应用「重要置顶（12秒）」或「屏蔽进岛」，全屏看视频时自动防打扰。',
            ],
            '发一条测试通知',
            lambda: self._on_test_notification(None),
        ))
        g_notif2 = Adw.PreferencesGroup(
            title='显示、隐私与专注',
            description='自动弹窗、验证码识别、同应用聚合与专注防打扰（不包含任何剪贴板历史监控）',
        )
        self._add_switch_row(g_notif2, 'island-notif-otp-copy', '验证码 / 取件码一键复制', '自动识别 4–8 位验证码并在通知卡片生成高亮复制按钮')
        self._add_switch_row(g_notif2, 'island-private-sharing', '共享屏幕时隐藏通知内容', '依赖系统隐私指示器，适用于灵动岛内的系统通知')
        focus_apps = Adw.EntryRow(title='专注应用 ID 或窗口类名（英文逗号分隔）')
        self.bridge.settings.bind('island-focus-apps', focus_apps, 'text', Gio.SettingsBindFlags.DEFAULT)
        g_notif2.add(focus_apps)
        self._add_switch_row(g_notif2, 'island-private-notifications', '隐藏通知内容', '灵动岛保留来源，隐藏正文、标题、验证码和历史入口')
        self._add_switch_row(g_notif2, 'island-notif-group-by-app', '同应用通知自动折叠聚合', '群消息连续到达时合并为单张带角标卡片，保持界面整洁')
        self._add_switch_row(g_notif2, 'island-notif-snooze', '卡片 15 分钟“稍后提醒”', '专注时点一下闹钟按钮先收起，15 分钟后再次提醒')
        self._add_switch_row(g_notif2, 'island-notif-history', '误关通知内存找回（不写盘）', '手滑关掉通知后可在快捷工具的“最近已关闭”里一键恢复')
        self._add_switch_row(g_notif2, 'island-notif-focus-auto', '全屏 / 会议自动静音普通弹窗', '检测到全屏看视频、游戏或飞书/腾讯会议窗口时仅放行置顶与关键词通知')
        self._add_switch_row(g_notif2, 'island-notif-quick-reply', '支持内联快捷回复输入框', '对提供回复入口的 D-Bus 活动显示输入框')

        kw_row = Adw.ActionRow(
            title='强提醒破冰关键词（逗号分隔）',
            subtitle='命中关键词的消息即使在全屏静音或被折叠时也会独立置顶弹出',
        )
        kw_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._keywords_entry = Gtk.Entry(placeholder_text='如 紧急, 取件码, 验证码, @所有人')
        self._keywords_entry.set_width_chars(24)
        kw_save_btn = Gtk.Button(label='保存')
        kw_save_btn.connect('clicked', self._on_save_keywords)
        kw_box.append(self._keywords_entry)
        kw_box.append(kw_save_btn)
        kw_row.add_suffix(kw_box)
        g_notif2.add(kw_row)
        notifications.append(g_notif2)

        self._g_island_apps = Adw.PreferencesGroup(
            title='本地应用适配与通知规则',
            description='一次性索引本地 .desktop 图标与名称（0 轮询），可针对单个软件设置“重要置顶（12秒）”或“屏蔽进岛”',
        )
        self._row_apps_summary = Adw.ActionRow(title='已扫描本机媒体 / 通讯 / 浏览器', subtitle='扫描中…')
        rescan_btn = Gtk.Button(label='重新扫描', valign=Gtk.Align.CENTER)
        rescan_btn.connect('clicked', self._on_rescan_apps_clicked)
        self._row_apps_summary.add_suffix(rescan_btn)
        self._g_island_apps.add(self._row_apps_summary)

        custom_row = Adw.ActionRow(
            title='手动添加应用规则',
            subtitle='输入 desktop ID、应用英文名或通知名（例如 feishu / wechat / qq）',
        )
        custom_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self._custom_app_entry = Gtk.Entry(placeholder_text='如 qq 或 org.telegram.desktop')
        self._custom_app_entry.set_width_chars(20)
        pin_add_btn = Gtk.Button(label='置顶')
        pin_add_btn.connect('clicked', lambda _b: self._on_add_custom_app_rule('pinned'))
        mute_add_btn = Gtk.Button(label='屏蔽', css_classes=['destructive-action'])
        mute_add_btn.connect('clicked', lambda _b: self._on_add_custom_app_rule('muted'))
        custom_box.append(self._custom_app_entry)
        custom_box.append(pin_add_btn)
        custom_box.append(mute_add_btn)
        custom_row.add_suffix(custom_box)
        self._g_island_apps.add(custom_row)

        self._app_rules_list = Gtk.ListBox(
            selection_mode=Gtk.SelectionMode.NONE,
            css_classes=['boxed-list'],
        )
        self._g_island_apps.add(self._app_rules_list)
        notifications.append(self._g_island_apps)
        from activation_settings import build_activation_group
        notifications.append(build_activation_group(self.bridge.settings))

        page = self._stack.add_titled(self._wrap_page(box), 'island', '灵动岛')
        page.set_icon_name('media-playback-start-symbolic')
        self._stack.add_titled(self._wrap_page(notifications), 'notifications', '通知管理')

    # ---------------- Page 2.5: Modular Features Store ----------------
    def _build_modules_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(self._make_tutorial_banner(
            '硬件事件与日常工具',
            [
                '所有模块均为事件驱动（0 轮询），不开启的模块不会监听任何系统信号。',
                '推荐打开「音量/亮度 OSD」「蓝牙弹窗」和「截图悬浮贴图（Pin）」，日常效率提升最明显。',
            ],
        ))

        g_hw = Adw.PreferencesGroup(
            title='设备与系统事件',
            description='可自由决定哪些硬件事件接管到灵动岛；不用的模块不注册任何系统监听',
        )
        self._add_switch_row(g_hw, 'island-enable-osd', '音量 / 亮度 / 大小写锁定接管灵动岛 OSD', '替换原生底部黑方框，按音量、屏幕亮度、键盘背光或 CapsLock 时在胶囊下方平滑呈现')
        self._add_switch_row(g_hw, 'island-enable-bluetooth', '蓝牙设备连接与电量弹窗', '耳机、鼠标、手柄连接瞬间弹出电量和设备图标卡片')
        self._add_switch_row(g_hw, 'island-enable-audio-mixer', '音频输出切换与分应用混音', '展开后可一键切换蓝牙耳机/扬声器，并单独调节各应用音量或静音')
        self._add_switch_row(g_hw, 'island-enable-power-events', '电源脉冲 / 低电量 / 高功耗预警与护电开关', '插拔充电器触发轻脉冲提示，展开支持切换性能档与 80% 电池上限（主板支持时）')
        self._add_switch_row(g_hw, 'island-enable-usb-mount', 'U 盘 / 移动硬盘即插即用与安全弹出卡', '接入外接存储后直接弹出卡片，支持一键打开目录或安全卸载')
        self._add_switch_row(g_hw, 'island-enable-network', '网络恢复与 VPN 连接状态提醒', '仅在 NetworkManager 状态切换时通知，0 轮询；展示 VPN 状态与局域网 IP')
        self._add_switch_row(g_hw, 'island-enable-privacy', '隐私占用状态指示点（麦克风 / 摄像头 / 录屏）', '检测到麦/摄像头/共享屏幕正在使用时，顶栏胶囊边缘亮起微光指示点')
        box.append(g_hw)

        g_hub = Adw.PreferencesGroup(
            title='文件中转站',
            description='拖到屏幕边缘暂存，右键打开更多操作。按 Ctrl+F 搜索，Ctrl+A 切换全选。',
        )
        self._add_switch_row(
            g_hub,
            'island-enable-drop-shelf',
            '启用中转站',
            '支持从文件管理器/浏览器跨应用拖入文件、截图或文本，切窗后再单条/批量拖出',
        )
        self._add_combo_row(
            g_hub,
            'drop-hub-edge',
            '吸附位置',
            '拖动手柄可预览吸附位置，三条边分别记住落点',
            [
                ('right', '右侧'),
                ('left', '左侧'),
                ('top', '顶部'),
            ],
        )
        self._add_switch_row(g_hub, 'drop-hub-wake', '拖动文件靠近边缘时展开', '仅拖动文件或图片时扩大手柄附近的接收范围，平时保持点击穿透')
        self._add_switch_row(g_hub, 'drop-hub-compact', '极简边缘手柄', '收起时只显示贴边细条，隐藏缩略图和数量')
        hover = self._add_switch_row(g_hub, 'drop-hub-hover', '悬停展开', '关闭后仍可点击手柄或拖入文件展开')
        delay = self._add_slider_row(g_hub, 'drop-hub-delay', '悬停延迟', '调高可减少鼠标经过时误触',
            100, 800, 50, is_int=True, unit=' ms', mark_custom=False)
        hover.bind_property('active', delay, 'sensitive', GObject.BindingFlags.SYNC_CREATE)
        positions = Adw.ExpanderRow(title='精调吸附位置', subtitle='侧边从上到下，顶部从左到右')
        g_hub.add(positions)
        for edge, title in [('left','左侧'),('right','右侧'),('top','顶部')]:
            self._add_slider_row(positions, 'drop-hub-offset-' + edge, title, '', 0, 100, 1,
                is_int=True, unit='%', mark_custom=False)
        self._add_switch_row(
            g_hub,
            'drop-hub-auto-remove',
            '拖出文件到目标应用后自动移出中转站',
            '开启后文件一旦成功拖出使用即自动清理条目；关闭则保留条目以便反复多次拖出',
        )
        self._add_combo_row(g_hub, 'drop-hub-expiry', '临时图片与文字保留时间',
            '仅清理未固定的文字和无路径图片。拖入的文件只记录路径，原件留在原处。',
            [('off','关闭'),('hour','1 小时'),('day','1 天'),('week','7 天')])

        hub_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        hub_box.append(self._make_tutorial_banner(
            '中转站与跨端流转',
            [
                '把文件/图片/文字拖向屏幕右侧细条即可暂存，也可开启「保持展开 · 连续收集」从多个窗口凑齐文件。',
                '在文件卡片上点击右键 → 「流转到设备…」，即可呼出球形终端流转盘，拖动中心球或单击设备球通过 LocalSend 后台发送并实时显示百分比。',
            ],
            '打开中转站',
            self._launch_drop_hub,
        ))
        motion_link = Adw.ActionRow(title='中转站动效', subtitle='与灵动岛共用时长和减弱动效设置', activatable=True)
        motion_link.add_suffix(Gtk.Image.new_from_icon_name('go-next-symbolic'))
        motion_link.connect('activated', lambda *_: self._focus_setting('island', self._motion_row))
        g_hub.add(motion_link)
        hub_box.append(g_hub)

        g_flow = Adw.PreferencesGroup(
            title='跨端流转',
            description='右键中转站文件选择「流转到设备…」。关闭设备面板后传输继续。',
        )
        from transfer_service import preferences
        preferences(g_flow)
        flow_row = Adw.ActionRow(title='中转站', subtitle='通过 LocalSend v2 与手机或其他电脑互传')
        open_hub_btn = Gtk.Button(label='呼出中转站', valign=Gtk.Align.CENTER)
        open_hub_btn.connect('clicked', lambda _b: self._launch_drop_hub())
        flow_row.add_suffix(open_hub_btn)
        g_flow.add(flow_row)
        hub_box.append(g_flow)
        hub_page = hub_box

        g_wf = Adw.PreferencesGroup(
            title='快捷工具与日程',
            description='面向 Ubuntu 办公与日常高频场景：收起时全部休眠，不占后台 CPU',
        )
        self._add_switch_row(g_wf, 'island-enable-downloads', '浏览器 / 系统下载实时进度上岛', '基于内核 FileMonitor 监听下载目录（0 轮询），完成后可直接打开文件或目录')
        self._add_switch_row(g_wf, 'island-enable-screenshot-card', '截图即时预览与屏幕悬浮贴图（Pin）', '新截图自动弹卡，支持复制图片、打开目录或把参考图钉在屏幕最上方')
        self._add_switch_row(g_hub, 'island-enable-lan-share', '中转站临时局域网快传（按需启动 HTTP）', '点击“快传”才启动单次本地文件下载链接，传完或超时自动关闭（无常驻服务）')
        self._add_switch_row(g_wf, 'island-enable-quick-tools', '展开底部微工具条（番茄钟 / 计算换算 / 便签 / 取色 / 防息屏 / 护眼）', '集成全能安全表达式计算器、单位换算、屏幕取色、轻量 Markdown 便签与防锁屏')
        self._add_switch_row(g_wf, 'island-enable-calendar', '系统日历会议倒计时提醒', '自动读取 GNOME 日历下场日程，会前 5 分钟通过单次定时器在胶囊浮现倒计时')
        self._add_switch_row(g_wf, 'island-pinplan', '使用 PinPlan 轻笺替代草稿',
            '手动打开时读取最近四条便签与未完成计划。关闭后可继续访问原草稿。')
        box.append(g_wf)

        weather_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        weather_box.append(self._make_tutorial_banner(
            '设备定位与天气（非 IP 定位）',
            [
                '在「天气城市」选「设备自动定位（系统 GeoClue2 · 非 IP）」后，天气会直接读取设备真实坐标而不是代理或宽带出口 IP。',
                '点击下方「立即检测设备位置」可立刻验证定位结果与所在城市；若尚未开启系统位置权限，点左侧开关即可一键开启。',
            ],
            '立即检测设备位置',
            self._on_probe_device_location,
        ))

        g_loc = Adw.PreferencesGroup(
            title='设备定位服务（GeoClue2 · 非 IP）',
            description='通过系统 GeoClue2 获取设备真实经纬度并反查城市；开启代理或出差换网时定位依然准确',
        )
        self._sys_loc_switch = Adw.SwitchRow(
            title='系统位置服务（org.gnome.system.location）',
            subtitle='允许桌面组件读取设备坐标；关闭时自动定位将回退到 /etc/geolocation 或提示开启',
        )
        self._sys_loc_switch.set_active(is_system_location_enabled())
        self._sys_loc_switch.connect('notify::active', self._on_sys_location_toggled)
        g_loc.add(self._sys_loc_switch)

        self._loc_probe_row = Adw.ActionRow(
            title='当前设备位置检测',
            subtitle='点击右侧按钮立即检测设备所在位置与气象站',
        )
        loc_btns = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        probe_btn = Gtk.Button(label='立即检测设备位置')
        probe_btn.connect('clicked', lambda _b: self._on_probe_device_location())
        sys_loc_btn = Gtk.Button(label='系统隐私设置')
        sys_loc_btn.connect('clicked', lambda _b: self._open_location_privacy_settings())
        loc_btns.append(probe_btn)
        loc_btns.append(sys_loc_btn)
        self._loc_probe_row.add_suffix(loc_btns)
        g_loc.add(self._loc_probe_row)
        weather_box.append(g_loc)

        g_wf = Adw.PreferencesGroup(title='天气与地点')
        self._add_switch_row(g_wf, 'island-enable-weather', '天气与降雨提醒', '按设置间隔刷新，失败自动重试。天气待机可单独使用')

        self._add_switch_row(g_wf, 'island-weather-compact', '天气极简显示', '仅图标和温度')
        self._add_switch_row(g_wf, 'island-weather-show-city', '天气显示城市', '天气模式下显示城市名')
        self._add_combo_row(g_wf, 'island-weather-source', '天气数据源', '国内省份+区县优先中央气象台，海外 Open-Meteo', [['auto','自动选择'],['nmc','中央气象台'],['open-meteo','Open-Meteo'],['wttr','wttr.in']])
        self._add_combo_row(g_wf, 'island-weather-left', '天气左侧', '', [['sunrise','日出'],['sunset','日落'],['wind','风向风力'],['humidity','湿度'],['feels','体感温度'],['none','隐藏']])
        self._add_combo_row(g_wf, 'island-weather-right', '天气右侧', '', [['sunrise','日出'],['sunset','日落'],['wind','风向风力'],['humidity','湿度'],['feels','体感温度'],['none','隐藏']])
        self._add_combo_row(g_wf, 'island-weather-card-mode', '天气悬浮卡片', '', [['auto','自动（小时优先）'],['current','当前实况'],['hourly','未来24小时'],['weekly','未来7天']])
        self._add_switch_row(g_wf,'island-weather-solar-tint','晨昏渐变玻璃','根据所选城市日出日落变化')
        self._add_slider_row(g_wf, 'island-weather-interval-min', '天气自动刷新间隔',
            '失败自动重试；关闭天气功能且不使用天气待机时停止', 5, 120, 5, is_int=True, unit='分钟', mark_custom=False)
        weather_model = Gtk.StringList.new([label for _, label in GLOBAL_WEATHER_CITIES])
        self._weather_city_combo = Adw.ComboRow(
            title='天气城市（支持全球城市）',
            subtitle='选择常用全球城市，或选“自定义”后在下方输入任意中/英文城市名或经纬度',
            model=weather_model,
        )
        self._weather_city_combo.connect('notify::selected', self._on_weather_city_combo_changed)
        g_wf.add(self._weather_city_combo)
        def apply_nmc_station(value, city):
            if self.bridge.settings.get_string('island-weather-source') not in ('auto', 'nmc'):
                self.bridge.set_value('island-weather-source', 'auto', mark_custom=False)
            self.bridge.set_value('island-weather-city', value, mark_custom=False)
            self._weather_city_entry.set_text(value)
            self._show_toast('已选择气象站点：'+city)
        add_nmc_location_rows(g_wf, self.bridge.settings, apply_nmc_station)

        weather_custom_row = Adw.ActionRow(
            title='自定义全球城市 / 坐标',
            subtitle='支持中英文城市名或经纬度，如：京都、Kyoto、Boston,US、35.68,139.77（留空即自动定位）',
        )
        weather_entry_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        self._weather_city_entry = Gtk.Entry(
            placeholder_text='上海 闵行 / Tokyo / NMC 城市网址',
            width_chars=22,
        )
        self._weather_city_entry.connect('activate', self._on_save_weather_city)
        weather_apply_btn = Gtk.Button(label='应用')
        weather_apply_btn.connect('clicked', self._on_save_weather_city)
        weather_entry_box.append(self._weather_city_entry)
        weather_entry_box.append(weather_apply_btn)
        weather_custom_row.add_suffix(weather_entry_box)
        g_wf.add(weather_custom_row)
        favorites = Adw.ComboRow(title='收藏地点', enable_search=True)
        def reload_places(*_):
            places = self.bridge.settings.get_strv('weather-favorites')
            favorites.set_model(Gtk.StringList.new(['选择收藏地点', *places]))
            favorites.set_selected(0)
        def choose_place(row, *_):
            index = row.get_selected()
            places = self.bridge.settings.get_strv('weather-favorites')
            if 0 < index <= len(places):
                location = places[index-1]
                if location.startswith('nmc:'):
                    apply_nmc_station(location, location)
                else:
                    self.bridge.set_value('island-weather-city', location, mark_custom=False)
        def change_places(_, remove):
            city = self.bridge.settings.get_string('island-weather-city')
            if not city:
                self._show_toast('请先应用一个具体地点')
                return
            places = [p for p in self.bridge.settings.get_strv('weather-favorites') if p != city]
            if not remove:
                places.insert(0, city)
            self.bridge.settings.set_strv('weather-favorites', places[:20])
        reload_places()
        favorites.connect('notify::selected', choose_place)
        self.bridge.settings.connect('changed::weather-favorites', reload_places)
        for remove, icon, tip in [(False,'starred-symbolic','收藏当前地点'),(True,'non-starred-symbolic','移除当前地点')]:
            button = Gtk.Button(icon_name=icon, valign=Gtk.Align.CENTER)
            button.set_tooltip_text(tip)
            button.connect('clicked', change_places, remove)
            favorites.add_suffix(button)
        g_wf.add(favorites)
        weather_box.append(g_wf)
        weather_page = weather_box

        g_dev = Adw.PreferencesGroup(
            title='开发者神器与多设备协同生态',
            description='打通手机、手表通知助手、终端长任务与场景自动化规则',
        )
        self._add_switch_row(g_dev, 'island-enable-gsconnect', 'GSConnect / 手机电量与消息联动', '已开启 GSConnect 时自动呈现手机电量卡片、通知与文件传输提示')
        self._add_switch_row(g_dev, 'island-enable-automation', '场景自动化策略（全屏静音 · 高分屏宽胶囊）', '全屏看视频/游戏自动抑制普通弹窗与着色器；2K/4K 大屏自动放宽胶囊最大宽度')

        self._hook_row = Adw.SwitchRow(
            title='终端长任务完成自动上岛（Bash / Zsh Hook >=15s）',
            subtitle='开启后自动安装 ~/.bashrc / ~/.zshrc 轻钩子：编译/下载/运行超过 15 秒完成时通知灵动岛',
        )
        self._hook_row.set_active(self.bridge.is_shell_hook_installed())
        self._hook_row.connect('notify::active', self._on_shell_hook_toggled)
        g_dev.add(self._hook_row)

        ctl_row = Adw.ActionRow(
            title='开放命令行工具 liquid-ctl',
            subtitle='示例：liquid-ctl push build --title "编译完成" --ttl 10  |  liquid-ctl share 文件名',
        )
        copy_ctl_btn = Gtk.Button(label='复制命令', valign=Gtk.Align.CENTER)
        copy_ctl_btn.connect('clicked', self._on_copy_ctl_example)
        ctl_row.add_suffix(copy_ctl_btn)
        g_dev.add(ctl_row)
        box.append(g_dev)

        page = self._stack.add_titled(self._wrap_page(box), 'modules', '功能模块')
        page.set_icon_name('application-x-addon-symbolic')
        self._stack.add_titled(self._wrap_page(hub_page), 'hub', '中转站')
        self._stack.add_titled(self._wrap_page(weather_page), 'weather', '天气')

    # ---------------- Page 3: Appearance ----------------
    def _build_appearance_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(self._make_tutorial_banner(
            '昼夜配色与玻璃质感',
            [
                '为白天（浅色主题）和晚上（深色主题）分别设置「玻璃背景色」与「文字颜色」，彻底避免黑底黑字或白底白字。',
                '点击画布下方的「白天 / 晚上」切换按钮可立刻预览两种模式下的文字清晰度。',
            ],
            '一键恢复美学默认配色',
            lambda: self._on_reset_day_night_colors(None),
        ))

        g_tint = Adw.PreferencesGroup(
            title='白天与晚上模式配色（背景色与文字色）',
            description='独立调配日间清透霜白与夜间深空曜石配色，保证任意背景下菜单与通知文字清晰可读',
        )
        self._add_color_row(g_tint, 'tint-color', '白天模式玻璃背景色', '浅色桌面下推荐高透霜白底色（默认 rgba(245,248,254,0.74)）')
        self._add_color_row(g_tint, 'light-mode-text-color', '白天模式文字颜色', '浅色玻璃上的菜单与通知文字颜色（默认深炭墨）')
        self._add_switch_row(g_tint, 'adaptive-theme-tint', '跟随系统深浅色自动切换昼夜配色', '开启后系统切换深浅主题时自动在白天与晚上两套配色间平滑切换')
        self._row_dark_tint = self._add_color_row(g_tint, 'dark-mode-tint-color', '晚上模式玻璃背景色', '深色桌面下推荐深空曜石蓝灰半透底色（默认 rgba(22,27,39,0.78)）')
        self._row_dark_text = self._add_color_row(g_tint, 'dark-mode-text-color', '晚上模式文字颜色', '深色玻璃上的菜单与通知文字颜色（默认柔亮雪白）')
        reset_color_row = Adw.ActionRow(
            title='恢复推荐美学昼夜配色',
            subtitle='将白天/晚上背景色与文字色一键恢复为经过对比度校验的默认配色',
        )
        reset_color_btn = Gtk.Button(label='恢复美学默认', valign=Gtk.Align.CENTER)
        reset_color_btn.connect('clicked', self._on_reset_day_night_colors)
        reset_color_row.add_suffix(reset_color_btn)
        g_tint.add(reset_color_row)
        box.append(g_tint)

        g_basic = Adw.PreferencesGroup(
            title='常用外观调节（新手调这 5 项就够了）',
            description='每条滑块下方的小竖线代表默认值，点最右侧撤销按钮可恢复单个参数',
        )
        self._add_slider_row(
            g_basic, 'tint-strength', '底色遮罩浓度（透明 ↔ 清晰）',
            '往左更透明像水晶，往右磨砂遮罩更浓、文字更清楚',
            0.0, 0.85, 0.01, as_percent=True, recommend='20% ~ 35%',
        )
        self._add_slider_row(
            g_basic, 'blur-radius', '背景磨砂程度',
            '往左背景轮廓清楚，往右背景更朦胧柔和（0 表示纯折射不模糊）',
            0, 32, 1, is_int=True, unit='px', recommend='6 ~ 14 px',
        )
        self._add_slider_row(
            g_basic, 'refraction-strength', '玻璃边缘立体折射感',
            '控制玻璃四边弯曲背景光线的强弱，往右更有“水滴放大镜”感',
            0.0, 1.0, 0.01, as_percent=True, recommend='70% ~ 90%',
        )
        self._add_slider_row(
            g_basic, 'specular-strength', '边缘高光亮度',
            '鼠标碰触和玻璃边角处闪亮的白色高光线条强度',
            0.0, 1.0, 0.01, as_percent=True, recommend='35% ~ 55%',
        )
        self._add_slider_row(
            g_basic, 'corner-radius', '胶囊圆角大小',
            '统一调整 Dock 底座、通知横幅与弹出窗口的圆润程度',
            6, 40, 1, is_int=True, unit='px', recommend='18 ~ 24 px',
        )
        box.append(g_basic)

        g_shim = Adw.PreferencesGroup(
            title='触碰流光（仅鼠标移入/点击时闪过，平时 0 耗电）',
            description='想要低调原生质感选“关闭流光”；喜欢交互呼吸感可选极光或暖金',
        )
        self._add_combo_row(
            g_shim,
            'shimmer-style',
            '流光风格',
            '选择鼠标触碰控件时边缘闪烁的流光颜色',
            [
                ('none', '关闭流光（克制内敛 · 默认）'),
                ('crystal', '纯白水晶（微弱清透边光）'),
                ('aurora', '极光双色（冰蓝 ↔ 紫罗兰）'),
                ('warm-gold', '暖金琥珀（温暖金色边光）'),
                ('prism', '棱镜彩虹（柔彩分光流光）'),
                ('custom', '自定义双色渐变'),
            ],
            mark_custom=True,
            on_change=self._on_shimmer_style_changed,
        )
        self._row_shim_primary = self._add_color_row(g_shim, 'shimmer-primary-color', '流光主色', '自定义渐变时的起始颜色')
        self._row_shim_secondary = self._add_color_row(g_shim, 'shimmer-secondary-color', '流光辅色', '自定义渐变时的结束颜色')
        self._row_shim_intensity = self._add_slider_row(
            g_shim, 'shimmer-intensity', '流光显眼度',
            '往左若隐若现，往右更鲜艳醒目',
            0.0, 1.0, 0.02, as_percent=True, recommend='45% ~ 70%',
        )
        self._row_shim_sweep = self._add_switch_row(g_shim, 'shimmer-sweep-on-touch', '移入时划过一道扫光', '鼠标刚碰到图标或卡片时沿对角线扫过一道光，扫完即停')
        self._row_shim_sweep_dur = self._add_slider_row(
            g_shim, 'shimmer-sweep-duration-ms', '扫光划过速度',
            '数值越小划过越干脆利落，越大越舒缓优雅',
            160, 900, 20, is_int=True, unit='ms', recommend='340 ~ 420 ms',
        )
        self._row_shim_band_width = self._add_slider_row(
            g_shim, 'shimmer-band-width', '扫光光带宽度',
            '往左是一道细锐亮线，往右是更宽柔的光晕',
            0.08, 0.65, 0.02, as_percent=True, recommend='24% ~ 32%',
        )
        box.append(g_shim)

        g_adv = Adw.PreferencesGroup(title='专家微调区')
        adv_expander = Adw.ExpanderRow(
            title='高级光学微调（一般无需修改）',
            subtitle='展开后可精细控制透镜弧度、边缘描边、彩虹色散与环绕溢光',
            expanded=False,
        )
        self._add_slider_row(
            adv_expander, 'bezel-width', '边缘弯曲宽度',
            '控制折射与高光从边框向内部延伸的宽度',
            6, 80, 1, is_int=True, unit='px', recommend='28 ~ 34 px',
        )
        self._add_slider_row(
            adv_expander, 'glass-thickness', '玻璃厚度感',
            '数值越大，边缘过渡越厚重有立体感',
            0.3, 5.0, 0.05, digits=2, recommend='1.35 ~ 1.60',
        )
        self._add_slider_row(
            adv_expander, 'rim-spread', '边缘柔和扩散度',
            '边缘折射往玻璃中心融化的柔和程度',
            1.0, 6.5, 0.1, digits=1, recommend='4.0 ~ 4.8',
        )
        self._add_slider_row(
            adv_expander, 'snell-curve', '透镜凸起弧度',
            '往右更像苹果 iOS 27 曲面玻璃边缘凸起',
            0.0, 1.0, 0.02, as_percent=True, recommend='45% ~ 65%',
        )
        self._add_slider_row(
            adv_expander, 'refraction-reach', '折射向内渗透范围',
            '边缘弯曲效果越过圆角继续向内延伸的像素',
            0, 48, 1, is_int=True, unit='px', recommend='12 ~ 18 px',
        )
        self._add_slider_row(
            adv_expander, 'fresnel-gloss', '结构边缘反光强度',
            '玻璃上下/左右对边自带的环境光条亮度',
            0.0, 1.0, 0.01, as_percent=True, recommend='80% ~ 92%',
        )
        self._add_slider_row(
            adv_expander, 'fresnel-width', '边缘光环粗细',
            '边角亮线的粗细倍率，过粗会偏卡通',
            0.5, 5.0, 0.1, digits=1, unit='倍', recommend='1.8 ~ 2.4 倍',
        )
        self._add_slider_row(
            adv_expander, 'fresnel-angle', '环境光照角度',
            '0° 照亮上下两边，可微调成侧上方斜射光',
            -180, 180, 5, is_int=True, unit='°', recommend='0° 或 -15°',
        )
        self._add_slider_row(
            adv_expander, 'rgb-fringing', '棱镜彩虹色散',
            '玻璃边缘轻微的红蓝紫分光效果（过高会发彩边）',
            0.0, 0.6, 0.01, as_percent=True, recommend='8% ~ 16%',
        )
        self._add_slider_row(
            adv_expander, 'edge-border', '细暗轮廓描边',
            '当玻璃叠在纯白窗口上时，靠这条细边分清轮廓',
            0.0, 1.0, 0.01, as_percent=True, recommend='40% ~ 55%',
        )
        self._add_slider_row(
            adv_expander, 'edge-glow', '环境色溢光',
            '让玻璃边缘微微吸收底下壁纸或窗口的彩色光芒',
            0.0, 1.0, 0.01, as_percent=True, recommend='45% ~ 60%',
        )
        self._add_slider_row(
            adv_expander, 'dock-glass-boost', '底部 Dock 玻璃强化倍率',
            '单独放大底部 Dock 胶囊的折射和高光，比其他部位更通透',
            0.6, 1.8, 0.05, digits=2, unit='倍', recommend='1.15 ~ 1.35 倍',
        )
        self._add_slider_row(
            adv_expander, 'frost-noise', '磨砂颗粒噪点',
            '模拟细砂玻璃颗粒质感；保持 0% 可少一层 GPU 处理更省电',
            0.0, 0.35, 0.01, as_percent=True, recommend='0%（省电）',
        )
        g_adv.add(adv_expander)
        box.append(g_adv)

        page = self._stack.add_titled(self._wrap_page(box), 'appearance', '外观调节')
        page.set_icon_name('applications-graphics-symbolic')

    # ---------------- Page 3: Surfaces & Interaction ----------------
    def _build_surfaces_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(self._make_tutorial_banner(
            '生效位置与顶栏',
            [
                '在这里按部位单独开关顶栏、Dock、通知中心、应用菜单和 Alt+Tab 弹窗的玻璃效果。',
                '全屏打开白色网页时，建议打开「智能自适应顶栏」，窗口最大化时会自动加深顶栏保证文字清晰。',
            ],
        ))

        g_topbar = Adw.PreferencesGroup(
            title='顶部状态栏',
            description='平时保持静态省电，鼠标滑过状态栏按钮时亮起胶囊高光',
        )
        self._add_switch_row(g_topbar, 'apply-top-bar', '开启顶部状态栏玻璃', '控制屏幕最上方状态栏是否应用玻璃样式')
        self._row_topbar_borderless = self._add_switch_row(
            g_topbar, 'top-bar-borderless', '通知栏无边框沉浸模式（手机状态栏风格）',
            '去掉顶部通知栏整体底框与上下边线，图标与灵动岛直接悬浮；鼠标移到某个图标时仅在局部亮起液态玻璃胶囊',
        )
        self._row_topbar_smart = self._add_switch_row(
            g_topbar, 'top-bar-smart-adaptive', '智能自适应顶栏（桌面轻透 ↔ 最大化加深）',
            '窗口最大化贴顶时自动加深通栏顶栏不透明度；“顶部悬浮玻璃岛”模式下有窗口最大化时自动贴边展开',
        )
        self._row_topbar_style = self._add_combo_row(
            g_topbar,
            'top-bar-style',
            '顶栏外观样式',
            '通栏玻璃贴合屏幕顶部；悬浮玻璃岛四周带圆角与边距',
            [
                ('static-glass', '静态壁纸通栏玻璃（最稳妥省电）'),
                ('floating-pill', '顶部悬浮玻璃岛（圆角边距胶囊）'),
                ('eco-css', '纯 CSS 静态玻璃（零 GPU 开销）'),
            ],
        )
        self._row_topbar_touch = self._add_switch_row(
            g_topbar, 'top-bar-touch-liquid', '鼠标移上去才亮起按钮胶囊',
            '移到左上角“应用”、中间时间或右上角图标时才出现玻璃高光，移开即关闭',
        )
        self._row_topbar_tint = self._add_color_row(g_topbar, 'top-bar-tint-color', '顶栏底色', '调节顶栏静态玻璃的冷暖基调', mark_custom=False)
        self._row_topbar_opacity = self._add_slider_row(
            g_topbar, 'top-bar-opacity', '顶栏底色不透明度',
            '全屏打开白色网页时，适当调高可避免顶栏白字看不清',
            0.0, 0.85, 0.02, mark_custom=False, as_percent=True, recommend='32% ~ 45%',
        )
        box.append(g_topbar)

        g_dock = Adw.PreferencesGroup(
            title='底部 Dock 栏与缩略预览',
            description='保留你现有的 Dash to Dock 布局与角标，只增加玻璃光学质感',
        )
        self._add_switch_row(g_dock, 'apply-dock', 'Dock 胶囊底座玻璃', '为底部 Dock 背景套用液态玻璃折射与高光边框')
        self._add_switch_row(g_dock, 'dock-preserve-tint', '保留原来 Dock 的底色', '开启后只叠加玻璃边光，不覆盖你原本的半透明底色')
        self._add_switch_row(g_dock, 'apply-dock-icons', '图标触碰高光与微弹', '鼠标移过 Dock 图标时显示局部透镜高光与轻微放大')
        self._add_switch_row(g_dock, 'apply-dock-preview', '窗口悬浮预览卡片玻璃化', '配合 Dock Hover Preview，让缩略图弹窗统一为玻璃卡片')
        box.append(g_dock)

        g_popups = Adw.PreferencesGroup(
            title='弹窗、通知与桌面概览',
            description='按需勾选想要套用玻璃效果的系统弹出面板',
        )
        self._add_switch_row(g_popups, 'apply-notifications', '桌面通知横幅', '收到通知时带玻璃边框，鼠标悬停或点击时亮起透镜高光')
        self._add_switch_row(g_popups, 'apply-notification-center', '通知中心与日历面板', '点击顶部时间弹出的日历和消息列表')
        self._add_switch_row(g_popups, 'apply-quick-settings', '右上角快捷设置面板', 'Wi-Fi、音量、电源模式所在的快捷控制菜单')
        self._add_switch_row(g_popups, 'apply-panel-menus', '顶栏所有图标弹出菜单', '包括左上角“应用”“位置”以及系统监控等弹出菜单')
        self._add_switch_row(g_popups, 'apply-overview-glass', '概览页面（搜索框与文件夹）', '按下 Super 键进入概览时给搜索栏与应用文件夹加上玻璃感')
        self._add_switch_row(g_popups, 'apply-system-osds', 'Alt+Tab 切换器、工作区与系统认证弹窗', '为系统 Alt+Tab 缩略图窗、Polkit 输密码弹窗等系统弹出层统一玻璃质感')
        self._add_switch_row(g_popups, 'apply-focus-border', '当前活动窗口流光焦框提示（轻量事件驱动）', '切焦点时只在窗口切换瞬间重绘一层极细强调边，平铺多窗一目了然')
        box.append(g_popups)

        g_phys = Adw.PreferencesGroup(title='鼠标触碰手感（进阶）')
        phys_exp = Adw.ExpanderRow(
            title='交互动画与点击反馈手感',
            subtitle='调整鼠标移入跟随高光、悬停放大、按压回弹的速度与幅度',
            expanded=False,
        )
        self._add_switch_row(phys_exp, 'hover-specular-follow', '高光跟随鼠标指针移动', '鼠标在图标或卡片内移动时，反光焦点跟着光标走')
        self._add_slider_row(
            phys_exp, 'hover-scale', '悬停轻微放大倍率',
            '鼠标移到图标或通知卡片上时的膨胀比例（1.00 表示不放大）',
            1.0, 1.16, 0.01, digits=2, unit='倍', recommend='1.05 ~ 1.06 倍',
        )
        self._add_slider_row(
            phys_exp, 'press-scale', '点击按下收缩倍率',
            '鼠标按下去瞬间的Q弹下沉比例（1.00 表示不收缩）',
            0.85, 1.0, 0.01, digits=2, unit='倍', recommend='0.94 倍',
        )
        self._add_slider_row(
            phys_exp, 'press-refraction-boost', '按下时高光强化幅度',
            '鼠标点击瞬间额外增强一圈锐利亮边',
            0.0, 0.8, 0.02, as_percent=True, recommend='32% ~ 42%',
        )
        self._add_slider_row(
            phys_exp, 'spring-duration-ms', '回弹动画时长',
            '越短越跟手省电，越长越有慢动作弹性感',
            90, 350, 10, is_int=True, unit='ms', recommend='170 ~ 210 ms',
        )
        g_phys.add(phys_exp)
        box.append(g_phys)

        page = self._stack.add_titled(self._wrap_page(box), 'surfaces', '生效位置')
        page.set_icon_name('preferences-desktop-display-symbolic')

    # ---------------- Page 4: Power & Maintenance ----------------
    def _build_power_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(self._make_tutorial_banner(
            '性能与维护',
            [
                '默认「触碰即渲」平时 0 GPU 占用，鼠标悬停或弹窗打开时才激活折射着色器。',
                '如果你刚同步了云端或本地代码，点击下方「立即同步」可立刻刷新桌面样式。',
            ],
            '立即同步桌面样式',
            lambda: self._on_force_sync(None),
        ))

        g_render = Adw.PreferencesGroup(
            title='性能与省电模式',
            description='默认“触碰即渲”兼顾颜值和续航：不碰桌面时零额外 GPU 占用',
        )
        self._add_combo_row(
            g_render,
            'render-mode',
            '整体渲染模式',
            '决定液态玻璃平时什么时候消耗显卡资源',
            [
                ('touch-only', '触碰即渲（平时休眠 · 推荐）'),
                ('adaptive', '全时动态折射（视觉最炫 · 较耗电）'),
                ('eco-css', '纯 CSS 省电玻璃（零着色器开销）'),
            ],
        )
        box.append(g_render)

        g_bat = Adw.PreferencesGroup(
            title='笔记本电池与系统省电联动',
            description='拔掉电源或电量偏低时自动切换到更省电的模式',
        )
        self._add_switch_row(g_bat, 'battery-auto-downgrade', '使用电池时自动限制功耗', '拔掉充电器后限制最高渲染档位以延长续航')
        self._row_bat_target = self._add_combo_row(
            g_bat,
            'battery-target-mode',
            '电池供电最高允许档位',
            '用电池时最多只开启到此档位',
            [
                ('touch-only', '触碰即渲（推荐）'),
                ('eco-css', '纯 CSS 省电模式'),
                ('paused', '暂停全部玻璃效果'),
            ],
        )
        self._row_bat_thresh = self._add_slider_row(
            g_bat, 'low-battery-threshold', '低电量自动保护阈值',
            '剩余电量低于此百分比时强制切换极省电方案',
            5, 50, 5, is_int=True, unit='%', mark_custom=False, recommend='20% ~ 25%',
        )
        self._row_bat_low_mode = self._add_combo_row(
            g_bat,
            'low-battery-mode',
            '触发低电量时的动作',
            '电量跌破上面阈值后采取的省电方式',
            [
                ('eco-css', '降级为纯 CSS 省电玻璃'),
                ('paused', '完全暂停液态玻璃效果'),
            ],
        )
        self._add_switch_row(g_bat, 'respect-power-saver', '跟随系统“省电模式”', '当你在右上角打开 Ubuntu 的“省电模式”时，自动暂停 GPU 着色器')
        box.append(g_bat)

        g_adv_power = Adw.PreferencesGroup(title='底层采样细节（进阶）')
        adv_power_exp = Adw.ExpanderRow(
            title='背景采集与休眠延迟设置（一般无需修改）',
            subtitle='控制鼠标离开后多久休眠，以及 Dock/弹窗何时采集真实下层窗口',
            expanded=False,
        )
        self._add_slider_row(
            adv_power_exp, 'idle-cooldown-ms', '鼠标离开后休眠等待',
            '离开控件后等几百毫秒再彻底卸载 GPU 效果（太短频繁切换，太长略费电）',
            80, 1200, 20, is_int=True, unit='ms', mark_custom=False, recommend='240 ~ 300 ms',
        )
        self._add_combo_row(
            adv_power_exp,
            'idle-dock-backdrop',
            '闲置时 Dock 底座背景策略',
            '鼠标未碰触底部 Dock 时底座如何渲染模糊',
            [
                ('smart-live', '智能按需折射 · 自动隐藏时零功耗（推荐）'),
                ('static-glass', '静态壁纸玻璃（极省电）'),
                ('css-only', '仅纯 CSS（完全关闭底座模糊）'),
                ('keep-dynamic', '始终实时折射下层窗口（耗电较高）'),
            ],
        )
        self._add_switch_row(adv_power_exp, 'touch-upgrade-dock-refraction', '鼠标悬停 Dock 时临时开启实时折射', '平时用静态玻璃省电，鼠标移上去才实时折射后面的窗口')
        self._add_switch_row(adv_power_exp, 'popup-live-backdrop', '弹窗打开时实时折射背后窗口', '只在菜单/弹窗打开时工作，关闭菜单后零开销')
        self._add_switch_row(adv_power_exp, 'dock-live-backdrop-when-autohide', 'Dock 自动隐藏时启用真实底层折射', 'Dock 平时隐藏收起，只有呼出时才折射后面的应用窗口')
        g_adv_power.add(adv_power_exp)
        box.append(g_adv_power)

        g_eco = Adw.PreferencesGroup(
            title='扩展状态与配置维护',
            description='如果界面没有变化，或想恢复到默认配置，可以在这里操作',
        )
        self._add_switch_row(
            g_eco, 'sync-blur-my-shell', '自动联动 Blur my Shell 模糊引擎',
            '开启后会自动接管并写入适配好的液态玻璃管线，关闭则不修改 BMS 配置',
        )

        self._ext_rows = {}
        ext_names = [
            ('liquid-glass-studio@lbg2002.github.io', 'Liquid Shell 主扩展（液态玻璃 + 灵动岛）'),
            ('blur-my-shell@aunetx', 'Blur my Shell（底层玻璃管线依赖）'),
            ('dash-to-dock@micxgx.gmail.com', 'Dash to Dock（底部 Dock 扩展）'),
            ('dock-hover-preview@kaleabcodes.dev', 'Dock Hover Preview（悬浮缩略图扩展）'),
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

        actions_row = Adw.ActionRow(
            title='同步、备份还原与重置',
            subtitle='遇到异常时可重新推送参数，或安全恢复全部默认参数',
        )
        btn_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)

        sync_btn = Gtk.Button(label='立即同步')
        sync_btn.connect('clicked', self._on_force_sync)
        restore_btn = Gtk.Button(label='还原 BMS 备份')
        restore_btn.connect('clicked', self._on_restore_bms)
        reset_btn = Gtk.Button(label='恢复全部默认', css_classes=['destructive-action'])
        reset_btn.connect('clicked', self._on_reset_defaults_clicked)

        btn_box.append(sync_btn)
        btn_box.append(restore_btn)
        btn_box.append(reset_btn)
        actions_row.add_suffix(btn_box)
        g_eco.add(actions_row)
        box.append(g_eco)

        page = self._stack.add_titled(self._wrap_page(box), 'power', '省电与维护')
        page.set_icon_name('battery-good-symbolic')

    # ---------------- Sync & Event Handlers ----------------
    def _on_settings_changed(self, _settings, key: str):
        if key in ('runtime-status-json', 'bms-backup-json'):
            return
        if key in ('island-notif-pinned-apps', 'island-notif-muted-apps'):
            self._rules_dirty = True
        if not self._refresh_id:
            self._refresh_id = GLib.idle_add(self._flush_changes)

    def _flush_changes(self):
        self._refresh_id = 0
        if self._rules_dirty and self._stack.get_visible_child_name() == 'notifications':
            self._rebuild_island_app_rules_list()
        self._refresh_all_ui()
        return GLib.SOURCE_REMOVE

    def _rebuild_island_app_rules_list(self):
        if not hasattr(self, '_app_rules_list'):
            return
        while True:
            child = self._app_rules_list.get_first_child()
            if child is None:
                break
            self._app_rules_list.remove(child)

        self._rules_dirty = False
        apps = self.bridge.discover_local_apps()
        pinned_cnt = sum(1 for a in apps if a['rule'] == 'pinned')
        muted_cnt = sum(1 for a in apps if a['rule'] == 'muted')
        self._row_apps_summary.set_subtitle(
            f'共发现 {len(apps)} 个高频适配应用 · 置顶 {pinned_cnt} 个 · 屏蔽 {muted_cnt} 个'
        )

        modes = [('default', '默认'), ('pinned', '重要置顶'), ('muted', '屏蔽进岛')]
        labels = [label for _, label in modes]

        prev_sync = getattr(self, '_syncing_ui', False)
        self._syncing_ui = True
        try:
            if not apps:
                empty = Adw.ActionRow(
                    title='暂未扫描到匹配的桌面应用',
                    subtitle='可在上方输入框直接按应用 ID 或名称添加通知规则',
                )
                self._app_rules_list.append(empty)
                return

            for item in apps[:24]:
                row = Adw.ActionRow(
                    title=item['name'],
                    subtitle=f"{item['categoryLabel']} · 标识：{item['key']}",
                )
                if item['gicon'] is not None:
                    icon = Gtk.Image.new_from_gicon(item['gicon'])
                else:
                    icon = Gtk.Image.new_from_icon_name('application-x-executable-symbolic')
                icon.set_pixel_size(24)
                row.add_prefix(icon)

                combo = Gtk.DropDown.new_from_strings(labels)
                combo.set_valign(Gtk.Align.CENTER)
                sel_idx = next((i for i, (m, _) in enumerate(modes) if m == item['rule']), 0)
                combo.set_selected(sel_idx)
                app_key = item['key']

                def _on_mode_changed(dd, _pspec, k=app_key):
                    if self._syncing_ui:
                        return
                    idx = dd.get_selected()
                    mode = modes[idx][0] if 0 <= idx < len(modes) else 'default'
                    self.bridge.set_notification_app_rule(k, mode)

                combo.connect('notify::selected', _on_mode_changed)
                row.add_suffix(combo)
                self._app_rules_list.append(row)
        finally:
            self._syncing_ui = prev_sync

    def _on_rescan_apps_clicked(self, _btn):
        self._rebuild_island_app_rules_list()
        self._show_toast('已重新索引本机 .desktop 桌面应用列表')

    def _on_add_custom_app_rule(self, mode: str):
        raw = self._custom_app_entry.get_text().strip()
        norm = self.bridge.set_notification_app_rule(raw, mode)
        if not norm:
            self._show_toast('请输入应用名称或 desktop ID')
            return
        self._custom_app_entry.set_text('')
        label = '重要置顶' if mode == 'pinned' else '屏蔽进岛'
        self._show_toast(f'已将「{norm}」设为{label}')

    def _refresh_all_ui(self):
        cfg = self.bridge.get_snapshot()
        instant = cfg.get('reduce-motion', False)
        self._stack.set_transition_duration(0 if instant else 150)
        self._preview_revealer.set_transition_duration(0 if instant else 200)
        for rev in self._tutorial_revealers:
            rev.set_transition_duration(0 if instant else 180)
        power_state = self._cached_power
        self._preview.update_state(cfg, power_state)

        self._syncing_ui = True
        try:
            for key, scale, val_label, reset_btn, default_val, is_int, digits, as_percent, unit in self._slider_handlers:
                val = cfg.get(key)
                if val is not None:
                    scale.set_value(float(val))
                    val_label.set_label(format_slider_value(float(val), is_int, digits, as_percent, unit))
                    reset_btn.set_sensitive(not values_match(val, default_val, is_int))

            for key, combo, options in self._combo_bindings:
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

            # Adaptive dark tint toggle
            adaptive_on = bool(cfg.get('adaptive-theme-tint', True))
            self._row_dark_tint.set_sensitive(adaptive_on)
            self._row_dark_text.set_sensitive(adaptive_on)
            tut_on = bool(cfg.get('tutorial-mode', False))
            for rev in self._tutorial_revealers:
                rev.set_reveal_child(tut_on)

            # Shimmer progressive visibility
            shimmer_style = cfg.get('shimmer-style', 'none')
            shimmer_enabled = shimmer_style != 'none'
            is_custom_shimmer = shimmer_style == 'custom'
            sweep_enabled = shimmer_enabled and bool(cfg.get('shimmer-sweep-on-touch', False))
            self._row_shim_primary.set_visible(is_custom_shimmer)
            self._row_shim_secondary.set_visible(is_custom_shimmer)
            self._row_shim_intensity.set_visible(shimmer_enabled)
            self._row_shim_sweep.set_visible(shimmer_enabled)
            self._row_shim_sweep_dur.set_visible(sweep_enabled)
            self._row_shim_band_width.set_visible(sweep_enabled)

            # Topbar sub-controls sensitivity
            topbar_on = bool(cfg.get('apply-top-bar', True))
            topbar_borderless = bool(cfg.get('top-bar-borderless', False))
            self._row_topbar_borderless.set_sensitive(topbar_on)
            self._row_topbar_touch.set_sensitive(topbar_on)
            for r in (self._row_topbar_smart, self._row_topbar_style, self._row_topbar_tint, self._row_topbar_opacity):
                r.set_sensitive(topbar_on and not topbar_borderless)

            # Battery auto-downgrade sensitivity
            bat_auto = bool(cfg.get('battery-auto-downgrade', True))
            self._row_bat_target.set_sensitive(bat_auto)
            self._row_bat_thresh.set_sensitive(bat_auto)
            self._row_bat_low_mode.set_sensitive(bat_auto)

            # Dynamic Island sensitivity gating
            island_on = bool(cfg.get('island-enabled', True))
            notif_on = bool(cfg.get('island-enable-notifications', True))
            for r in (
                self._row_island_pos,
                self._row_island_width,
                self._row_island_wheel,
                self._row_island_mpris,
                self._row_island_notifs,
                self._row_island_dbus,
                self._row_island_pill_glow,
                self._row_island_refract,
                self._row_island_accent,
            ):
                r.set_sensitive(island_on)
            self._row_island_suppress_banner.set_sensitive(island_on and notif_on)
            self._row_island_clock.set_sensitive(island_on and cfg.get('island-position', 'center') == 'center')
            if hasattr(self, '_keywords_entry'):
                kw_text = ', '.join(cfg.get('island-notif-keywords', []))
                if not self._keywords_entry.has_focus() and self._keywords_entry.get_text() != kw_text:
                    self._keywords_entry.set_text(kw_text)
            if hasattr(self, '_g_island_apps'):
                self._g_island_apps.set_sensitive(island_on)
            if hasattr(self, '_weather_city_combo') and hasattr(self, '_weather_city_entry'):
                cur_city = cfg.get('island-weather-city', '')
                if not self._weather_city_entry.has_focus() and self._weather_city_entry.get_text() != cur_city:
                    self._weather_city_entry.set_text(cur_city)
                preset_vals = [v for v, _ in GLOBAL_WEATHER_CITIES]
                if cur_city in preset_vals and cur_city != '__custom__':
                    target_idx = preset_vals.index(cur_city)
                else:
                    target_idx = len(GLOBAL_WEATHER_CITIES) - 1
                if self._weather_city_combo.get_selected() != target_idx:
                    self._weather_city_combo.set_selected(target_idx)
        finally:
            self._syncing_ui = False

    def _on_reset_day_night_colors(self, _btn):
        self.bridge.suppress_custom_mark = True
        try:
            for k in ('tint-color', 'dark-mode-tint-color', 'light-mode-text-color', 'dark-mode-text-color'):
                self.bridge.settings.reset(k)
        finally:
            self.bridge.suppress_custom_mark = False
        self.bridge.call_extension_dbus('ForceSync')
        self._show_toast('已恢复默认昼夜美学背景色与文字色')

    def _launch_drop_hub(self):
        exe = shutil.which('liquid-drop-hub')
        cmd = [exe] if exe else [sys.executable, str(APP_DIR / 'drop_hub.py')]
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._show_toast('已启动屏幕边缘中转站（查看屏幕右侧边缘细条）')
        except Exception:
            self._show_toast('无法启动文件中转站')

    def _on_sys_location_toggled(self, row, _pspec):
        if getattr(self, '_syncing_ui', False):
            return
        want = bool(row.get_active())
        if set_system_location_enabled(want):
            self._show_toast('已开启系统位置服务，GeoClue2 设备定位已就绪' if want else '已关闭系统位置服务')
        else:
            self._show_toast('无法写入 org.gnome.system.location，请在系统设置中手动开启')

    def _open_location_privacy_settings(self):
        for args in (['gnome-control-center', 'location'], ['gnome-control-center', 'privacy']):
            try:
                subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                continue
        self._show_toast('未找到 gnome-control-center')

    def _on_probe_device_location(self):
        if hasattr(self, '_loc_probe_row'):
            self._loc_probe_row.set_subtitle('正在通过系统 GeoClue2 读取设备坐标…')

        def work():
            res = probe_device_location(timeout_sec=5.5)
            GLib.idle_add(self._on_probe_device_location_done, res)

        threading.Thread(target=work, daemon=True).start()

    def _on_probe_device_location_done(self, res: dict):
        if self._closing:
            return GLib.SOURCE_REMOVE
        if res.get('ok'):
            city = res.get('city', '')
            lat, lon = res.get('lat', 0.0), res.get('lon', 0.0)
            src = 'GeoClue2' if res.get('source') == 'geoclue2' else '系统静态坐标 (/etc/geolocation)'
            if hasattr(self, '_loc_probe_row'):
                self._loc_probe_row.set_subtitle(f'{city}（{lat:.4f}, {lon:.4f} · {src}）')
            self.bridge.set_value('island-weather-city', 'auto:device', mark_custom=False)
            self._show_toast(f'设备定位成功：{city}')
        else:
            err = res.get('error', '设备定位失败')
            if hasattr(self, '_loc_probe_row'):
                self._loc_probe_row.set_subtitle(err)
            self._show_toast(err)
        return GLib.SOURCE_REMOVE

    def _on_shimmer_style_changed(self, style: str):
        if style == 'none':
            self.bridge.set_value('shimmer-sweep-on-touch', False, mark_custom=True)
        else:
            if self.bridge.settings.get_double('shimmer-intensity') <= 0.01:
                self.bridge.set_value('shimmer-intensity', 0.55, mark_custom=True)

    def _refresh_telemetry(self, scan=True):
        if self._telemetry_busy or self._closing:
            return
        self._telemetry_busy = True
        def work():
            try:
                status = self.bridge.get_runtime_status()
                extensions = self.bridge.get_extension_infos() if scan else self._cached_extensions
            except Exception:
                status, extensions = None, {}
            GLib.idle_add(self._apply_telemetry, status, extensions)
        threading.Thread(target=work, daemon=True).start()

    def _apply_telemetry(self, st, ext_infos):
        self._telemetry_busy = False
        if self._closing or st is None:
            return GLib.SOURCE_REMOVE
        self._cached_extensions = ext_infos
        self._cached_power = st
        cfg = self.bridge.get_snapshot()
        self._preview.update_state(cfg, {
            'onBattery': st.get('onBattery', False),
            'batteryPercent': st.get('batteryPercent', -1),
            'powerProfile': st.get('powerProfile', 'balanced'),
        })

        mode_names = {
            'touch-only': '触碰即渲（平时休眠省电）',
            'adaptive': '全时动态折射',
            'eco-css': '纯 CSS 零着色器省电',
            'paused': '已暂停',
        }
        m = mode_names.get(st.get('effectiveMode', 'touch-only'), '触碰即渲')
        bat_text = (
            f"电池供电 {round(st['batteryPercent'])}%"
            if st.get('onBattery') and st.get('batteryPercent', -1) >= 0
            else ('电池供电' if st.get('onBattery') else '已接通电源')
        )
        prof_map = {'power-saver': '省电档', 'balanced': '平衡档', 'performance': '性能档'}
        prof = prof_map.get(st.get('powerProfile', 'balanced'), st.get('powerProfile', 'balanced'))
        self._row_effective.set_subtitle(f"{m} · {bat_text}（系统{prof}）— {st.get('reason', '')}")

        isl = st.get('island', {})
        unread = int(isl.get('unreadNotifications', 0) or 0)
        unread_text = f" · 未读通知 {unread} 条" if unread > 0 else ""
        if not cfg.get('island-enabled', True):
            self._row_island_status.set_subtitle('已关闭（零监听 · 时钟保持原生居中）')
        elif st.get('dbusConnected') and isl.get('active'):
            clk = '时钟已右移让位' if isl.get('clockRelocated') else '时钟原位'
            self._row_island_status.set_subtitle(
                "正在显示实时活动"
                f" · 活动队列 {isl.get('count', 1)} 个{unread_text} · {clk}"
            )
        elif st.get('dbusConnected'):
            self._row_island_status.set_subtitle(
                f"事件监听待命中（0 轮询）· 播放音乐、收到通知或调用 D-Bus 后自动浮出{unread_text}"
            )
        else:
            self._row_island_status.set_subtitle('扩展尚未在当前会话激活；上方画布可直接点击胶囊预览效果')

        if st.get('dbusConnected'):
            self._row_gpu.set_subtitle(
                f"已正常连接桌面 · 当前正在绘制 {st.get('activeEffects', 0)} 个交互光效 · "
                f"已接管 {st.get('boundActors', 0)} 个界面元素 · "
                f"BMS 模糊引擎：{'已同步' if st.get('bmsSynced') else '未同步'}"
            )
        else:
            self._row_gpu.set_subtitle(
                '桌面扩展当前未在当前登录会话中激活（如刚安装或更新代码，注销重登后即可生效；上方预览画布可随时实时调试）'
            )

        for uuid, row in self._ext_rows.items():
            info = ext_infos.get(uuid, {})
            row.set_subtitle(f"{info.get('state', '未知')}（{uuid}）")
        core_info = ext_infos.get('liquid-glass-studio@lbg2002.github.io', {})
        if hasattr(self, '_enable_ext_btn'):
            self._enable_ext_btn.set_sensitive(not core_info.get('active', False))
            self._enable_ext_btn.set_label('运行中' if core_info.get('active') else '启用扩展')

    def _on_preset_clicked(self, _btn, preset_id: str):
        if self.bridge.apply_preset(preset_id):
            preset = next((p for p in self.bridge.presets if p['id'] == preset_id), None)
            display_name = preset['name'] if preset else preset_id
            self._show_toast(f'已套用预设：{display_name}')

    def _on_quick_adjust(self, _btn, updates: dict, toast_msg: str):
        self.bridge.apply_quick_adjust(updates, mark_custom=True)
        self._show_toast(toast_msg)

    def _on_test_island(self, _btn):
        if self.bridge.send_test_island():
            self._show_toast('已推送 10 秒灵动岛演示卡片，请查看屏幕顶部正中央')
        else:
            self._show_toast('扩展未在当前桌面会话连接，请先启用扩展或重登会话（可在上方画布点击胶囊预览）')

    def _on_test_notification(self, _btn):
        if self.bridge.send_test_notification():
            self._show_toast('已发出测试通知，把鼠标移到桌面弹出的通知卡片上试试看')
        else:
            self._show_toast('无法发送桌面通知')

    def _on_enable_extension(self, _btn):
        ok, msg = self.bridge.enable_extension()
        self._show_toast(msg)
        self._refresh_telemetry()

    def _on_force_sync(self, _btn):
        if self.bridge.call_extension_dbus('ForceSync'):
            self._show_toast('已立刻同步全部设置到桌面与 Blur my Shell')
        else:
            self._show_toast('已保存参数（扩展运行后自动生效）')
        self._refresh_telemetry()

    def _on_restore_bms(self, _btn):
        if self.bridge.call_extension_dbus('RestoreBmsBackup'):
            self._show_toast('已还原 Blur my Shell 原始备份配置')
        else:
            self._show_toast('未找到可还原的备份或桌面扩展未激活')
        self._refresh_telemetry()

    def _on_reset_defaults_clicked(self, _btn):
        if hasattr(Adw, 'AlertDialog'):
            dialog = Adw.AlertDialog.new(
                '恢复全部默认设置？',
                '所有透明浓度、模糊程度、流光与开关都会回到最初的推荐状态。新增联动将关闭；配对凭据需单独撤销。',
            )
            dialog.add_response('cancel', '取消')
            dialog.add_response('reset', '确认恢复')
            dialog.set_response_appearance('reset', Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response('cancel')
            dialog.set_close_response('cancel')
            dialog.connect('response', self._on_reset_dialog_response)
            dialog.present(self)
        else:
            self.bridge.reset_defaults()
            self._show_toast('已恢复全部默认推荐设置')

    def _on_reset_dialog_response(self, _dialog, response: str):
        if response == 'reset':
            self.bridge.reset_defaults()
            self._show_toast('已恢复全部默认推荐设置')

    def _on_save_keywords(self, _btn):
        raw = self._keywords_entry.get_text()
        parts = [p.strip() for p in raw.replace('，', ',').split(',') if p.strip()]
        self.bridge.set_value('island-notif-keywords', parts, mark_custom=False)
        self._show_toast(f'已更新 {len(parts)} 个强提醒破冰关键词')

    def _on_weather_city_combo_changed(self, row, _pspec):
        if getattr(self, '_syncing_ui', False):
            return
        idx = row.get_selected()
        if idx < 0 or idx >= len(GLOBAL_WEATHER_CITIES):
            return
        val, label = GLOBAL_WEATHER_CITIES[idx]
        if val == '__custom__':
            self._weather_city_entry.grab_focus()
            return
        self._syncing_ui = True
        try:
            self._weather_city_entry.set_text(val)
        finally:
            self._syncing_ui = False
        self.bridge.set_value('island-weather-city', val, mark_custom=False)
        self._show_toast('已切换天气位置：自动定位' if not val else f'已设置天气城市：{label}')

    def _on_save_weather_city(self, _widget):
        city = self._weather_city_entry.get_text().strip()
        self.bridge.set_value('island-weather-city', city, mark_custom=False)
        self._show_toast('已设置天气位置：自动定位' if not city else f'已设置天气城市：{city}')

    def _on_shell_hook_toggled(self, row, _pspec):
        if getattr(self, '_syncing_ui', False):
            return
        want = bool(row.get_active())
        ok = self.bridge.set_shell_hook_installed(want)
        if ok:
            self._show_toast('已安装终端长任务 Hook（重新打开终端即生效）' if want else '已卸载终端长任务 Hook')
        else:
            self._show_toast('操作 Shell 启动脚本失败，请检查 ~/.bashrc / ~/.zshrc 权限')

    def _on_copy_ctl_example(self, _btn):
        cmd = 'liquid-ctl push build --title "编译完成" --subtitle "耗时 24s" --ttl 10'
        display = Gdk.Display.get_default()
        if display:
            display.get_clipboard().set(cmd)
        self._show_toast('已复制 liquid-ctl 示例命令')

    def _on_export_config(self, _btn):
        dialog = Gtk.FileDialog(title='导出 Liquid Shell 配置', initial_name='liquid-shell-config.json')
        dialog.save(self, None, self._on_export_finish)

    def _on_export_finish(self, dialog, res):
        try:
            gfile = dialog.save_finish(res)
            path = gfile.get_path()
            if path:
                Path(path).write_text(self.bridge.export_config_json(), encoding='utf-8')
                self._show_toast(f'已导出配置：{Path(path).name}')
        except GLib.Error as err:
            if not (hasattr(Gtk, 'DialogError') and err.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED)):
                self._show_toast('配置导出失败：无法写入所选文件')
        except Exception:
            self._show_toast('配置导出失败：发生未知错误')

    def _on_import_config(self, _btn):
        dialog = Gtk.FileDialog(title='导入 Liquid Shell 配置')
        dialog.open(self, None, self._on_import_finish)

    def _on_import_finish(self, dialog, res):
        try:
            gfile = dialog.open_finish(res)
            path = gfile.get_path()
            if not path:
                self._show_toast('配置导入失败：未获取到有效本地路径')
                return
            raw = Path(path).read_text(encoding='utf-8')
            if self.bridge.import_config_json(raw):
                self._show_toast(f'已导入配置：{Path(path).name}')
            else:
                self._show_toast('配置文件格式或参数范围无效，已原子拒绝导入')
        except GLib.Error as err:
            if not (hasattr(Gtk, 'DialogError') and err.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED)):
                self._show_toast('配置导入失败：无法读取所选文件')
        except Exception:
            self._show_toast('配置导入失败：文件编码或格式无效')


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
