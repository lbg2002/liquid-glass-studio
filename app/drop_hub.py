#!/usr/bin/python3
"""Huawei SuperHub-style edge-docked File Transfer Station for Liquid Shell."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Optional

import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

try:
    gi.require_version('GLibUnix', '2.0')
    from gi.repository import GLibUnix
except Exception:
    GLibUnix = None

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from drop_hub_dnd import DropHubDndController
from drop_hub_reveal import reveal_file
from drop_hub_logic import drag_zone, stack_items, duplicates, HubItem, HubStore, compute_window_geometry, format_size, safe_zip_items

SCHEMA_ID = 'org.gnome.shell.extensions.liquid-glass-studio'
SCHEMA_DIR = ROOT_DIR / 'extension' / 'schemas'
HUB_APP_ID = 'io.github.lbg2002.LiquidShell.DropHub'

HOVER_DELAY_MS = 250
DRAWER_LEAVE_COLLAPSE_MS = 220
DND_LEAVE_COLLAPSE_MS = 350
DRAG_OUT_COLLAPSE_MS = 350
DROP_SUCCESS_COLLAPSE_MS = 1200
DROP_DUP_COLLAPSE_MS = 900
PICK_FILES_COLLAPSE_MS = 600

IDLE_STRIP_THICK = 9
IDLE_STRIP_LEN_TOP = 136
IDLE_STRIP_LEN_SIDE = 112

HUB_CSS = """
window.hub-window {
    background-color: transparent;
    background-image: none;
    box-shadow: none;
    border: none;
}

.hub-handle {
    background: linear-gradient(145deg, rgba(45, 55, 74, 0.97), rgba(13, 17, 26, 0.96));
    transition: background-color 120ms ease-out, border-color 120ms ease-out;
    border: 1px solid rgba(255, 255, 255, 0.34);
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.38);
    padding: 0 10px;
    color: #F4F8FF;
}
.hub-handle.edge-right {
    border-radius: 14px 0 0 14px;
    border-right: none;
    padding: 8px 0;
}
.hub-handle.edge-left {
    border-radius: 0 14px 14px 0;
    border-left: none;
    padding: 8px 0;
}
.hub-handle.edge-top {
    border-radius: 0 0 15px 15px;
    border-top: none;
}
.hub-handle.has-items {
    border-color: rgba(123, 224, 255, 0.78);
}
.hub-handle.dropping {
    background: linear-gradient(180deg, rgba(44, 78, 108, 0.96), rgba(24, 48, 72, 0.98));
    border-color: #7BE0FF;
}
.hub-handle.expanded {
    background: linear-gradient(180deg, rgba(54, 66, 92, 0.94), rgba(32, 39, 56, 0.96));
    border-color: rgba(123, 224, 255, 0.65);
}
.hub-handle.idle-ghost {
    background: rgba(20, 25, 35, 0.48);
    border: 1px solid rgba(255, 255, 255, 0.34);
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.16);
    padding: 0;
    min-height: 0;
    min-width: 0;
}
.hub-handle.edge-right.idle-ghost {
    border-radius: 8px 0 0 8px;
    border-right: none;
}
.hub-handle.edge-left.idle-ghost {
    border-radius: 0 8px 8px 0;
    border-left: none;
}
.hub-handle.edge-top.idle-ghost {
    border-radius: 0 0 8px 8px;
    border-top: none;
}

.hub-handle.idle-ghost.has-items {
    background-color: rgba(43, 121, 184, 0.85);
    border-color: rgba(167, 233, 255, 0.82);
}
.hub-handle.idle-ghost:hover {
    background-color: rgba(58, 152, 222, 0.95);
    border-color: #c1efff;
}
.hub-handle.has-items:hover {
    box-shadow: 0 0 14px rgba(96, 192, 255, 0.48);
}
.hub-handle.armed, .hub-handle.idle-ghost.armed {
    background: rgba(55, 162, 229, 0.96);
    border-color: #c5f6ff;
    box-shadow: 0 0 17px rgba(61, 179, 255, 0.75);
}
.hub-handle-grip {
    background-color: rgba(255, 255, 255, 0.78);
    border-radius: 99px;
}
.hub-handle.idle-ghost .hub-handle-grip {
    background-color: rgba(255, 255, 255, 0.62);
}
.hub-handle.has-items .hub-handle-grip,
.hub-handle.dropping .hub-handle-grip {
    background-color: #7BE0FF;
}
.hub-handle-title {
    font-size: 12px;
    font-weight: 700;
    color: rgba(244, 248, 255, 0.94);
}
.hub-handle-count {
    font-size: 10.5px;
    font-weight: 800;
    color: #0D131D;
    background-color: #7BE0FF;
    border-radius: 99px;
    padding: 1px 2px;
    min-width: 14px;
}

.hub-drawer {
    background: linear-gradient(160deg, #202531, #10131b);
    border: 1px solid rgba(255, 255, 255, 0.24);
    border-radius: 22px;
    box-shadow: 0 10px 22px rgba(0, 0, 0, 0.36);
    padding: 10px 12px;
    color: #F6F9FF;
}
.hub-drawer.edge-top {
    border-radius: 0 0 22px 22px;
    border-top: none;
}
.hub-drawer.edge-left {
    border-radius: 0 22px 22px 0;
    border-left: none;
}
.hub-drawer.edge-right {
    border-radius: 22px 0 0 22px;
    border-right: none;
}
.hub-drawer.dropping {
    border-color: #7BE0FF;
    box-shadow: inset 0 0 0 1px rgba(123,224,255,0.58);
    background: linear-gradient(160deg, rgba(34, 54, 78, 0.95), rgba(22, 34, 52, 0.97));
}
.hub-drawer.dropping.edge-top {
    border-top: none;
}
.hub-drawer.dropping.edge-left {
    border-left: none;
}
.hub-drawer.dropping.edge-right {
    border-right: none;
}

.hub-title {
    font-size: 15px;
    font-weight: 700;
    color: #F7FAFF;
}
.hub-badge {
    background-color: rgba(123, 224, 255, 0.22);
    border: 1px solid rgba(123, 224, 255, 0.36);
    color: #93E8FF;
    border-radius: 99px;
    padding: 2px 8px;
    font-size: 11.5px;
    font-weight: 700;
}
.hub-status {
    font-size: 12px;
    font-weight: 600;
    color: #A6ECFF;
    background: rgba(123, 224, 255, 0.12);
    border: 1px solid rgba(123, 224, 255, 0.24);
    border-radius: 10px;
    padding: 4px 10px;
}

.hub-icon-btn.pinned,
.hub-icon-btn.active {
    background: rgba(123, 224, 255, 0.28);
    border-color: rgba(123, 224, 255, 0.65);
    color: #A6ECFF;
}

.hub-empty-box {
    border: none;
    border-radius: 16px;
    padding: 8px;
    background: transparent;
}
.hub-drawer.dropping .hub-empty-box {
    border-color: #7BE0FF;
    background: rgba(123, 224, 255, 0.12);
}
.hub-empty-title {
    font-size: 14px;
    font-weight: 600;
    color: rgba(246, 250, 255, 0.96);
}
.hub-empty-sub {
    font-size: 12px;
    color: rgba(218, 228, 244, 0.76);
}

.hub-grid, .hub-grid > flowboxchild {
    background: transparent;
    padding: 0;
    border: none;
    box-shadow: none;
}
.hub-cell {
    padding: 0;
    border-radius: 16px;
    border: 1px solid transparent;
    background: transparent;
    box-shadow: none;
}
.hub-cell:hover { background: rgba(255,255,255,0.075); }
.hub-cell.selected {
    background: rgba(75, 150, 255, 0.19);
    border-color: rgba(112, 177, 255, 0.75);
}
.hub-tile, .hub-tile:hover, .hub-tile:checked, .hub-tile:active {
    background: transparent;
    border: none;
    box-shadow: none;
    text-shadow: none;
    padding: 12px 3px 8px;
    color: #f1f4fa;
    font-size: 12px;
    font-weight: 500;
    border-radius: 15px;
}
.hub-tile:focus-visible { outline: 2px solid #92c4ff; outline-offset: -2px; }
.hub-more > button {
    padding: 1px;
    min-width: 20px;
    min-height: 20px;
    background: transparent;
    color: #b8c5d9;
    border: none;
    box-shadow: none;
    border-radius: 9px;
}
.hub-more > button:hover { background: rgba(255,255,255,0.16); color: white; }
.hub-check { background: #3886f6; color: white; padding: 2px; border-radius: 12px; }
.hub-star { color: #ffce70; }
.hub-popover > contents {
    background: #202632;
    padding: 5px;
    border: 1px solid rgba(255,255,255,0.15);
    border-radius: 16px;
    color: #f3f6fd;
}
.hub-popover button {
    background: transparent;
    color: #f3f6fd;
    padding: 6px 12px;
    box-shadow: none;
    border: none;
    border-radius: 9px;
}
.hub-popover button:hover { background: rgba(130,177,244,0.20); }
.hub-popover button.remove { color: #ff999b; }
.hub-drawer searchentry, .hub-drawer dropdown > button {
    background: #282e39;
    color: #eef3ff;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 12px;
    box-shadow: none;
}
.hub-drawer searchentry text { color: #eef3ff; }
.hub-drawer searchentry placeholder { color: #acb8cb; }
.hub-icon-btn, .hub-head-menu > button {
    min-height: 28px;
    min-width: 28px;
    padding: 2px;
    background: transparent;
    color: #d8e2f1;
    border: none;
    box-shadow: none;
    border-radius: 10px;
}
.hub-icon-btn:hover, .hub-head-menu > button:hover { background: rgba(255,255,255,0.10); }
.hub-head-title { color: #f5f8ff; font-size: 16px; font-weight: 700; }
.hub-empty-icon { color: #87bcff; }
.hub-drag-pill {
    background: linear-gradient(135deg, rgba(123, 224, 255, 0.30), rgba(80, 165, 255, 0.26));
    border: 1px solid rgba(123, 224, 255, 0.60);
    border-radius: 16px;
    padding: 4px 12px;
    font-size: 13px;
    font-weight: 700;
    color: #E8FAFF;
}
.hub-stack-tile {
    color: #d6f2ff;
    background-color: #26394e;
    border: 1px solid rgba(180, 224, 255, 0.78);
    padding: 2px;
    border-radius: 6px;
    box-shadow: 1px 1px 3px rgba(0, 0, 0, 0.32);
}
.hub-drag-count {
    color: white;
    font-weight: 700;
    padding: 8px 16px;
    border-radius: 20px;
    background-color: rgba(24, 83, 146, 0.95);
    border: 1px solid rgba(172, 220, 255, 0.65);
}
.hub-drawer.sending .hub-drag-pill {
    background: rgba(65, 196, 161, 0.26);
    border-color: rgba(130, 243, 203, 0.75);
}
.hub-drag-pill:hover {
    background: linear-gradient(135deg, rgba(123, 224, 255, 0.44), rgba(80, 165, 255, 0.38));
}
"""


def _load_settings() -> Optional[Gio.Settings]:
    required = ('drop-hub-hover', 'drop-hub-delay', 'drop-hub-compact', 'drop-hub-expiry', 'drop-hub-edge', 'drop-hub-auto-remove', 'island-enable-lan-share')
    try:
        default_src = Gio.SettingsSchemaSource.get_default()
        schema = None
        if (SCHEMA_DIR / 'gschemas.compiled').is_file():
            local_src = Gio.SettingsSchemaSource.new_from_directory(
                str(SCHEMA_DIR), default_src, False
            )
            schema = local_src.lookup(SCHEMA_ID, False)
        if schema is None and default_src is not None:
            schema = default_src.lookup(SCHEMA_ID, True)
        if schema is not None and all(schema.has_key(k) for k in required):
            return Gio.Settings.new_full(schema, None, None)
    except Exception:
        pass
    return None


class DropHubWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, edge_override: Optional[str] = None):
        super().__init__(application=app, title='Liquid Drop Hub')
        self._settings = _load_settings()
        self._edge = self._resolve_edge(edge_override)
        self._auto_remove = bool(self._settings.get_boolean('drop-hub-auto-remove')) if self._settings else False
        self._lan_share_enabled = bool(self._settings.get_boolean('island-enable-lan-share')) if self._settings else False

        self.store = HubStore(Path(GLib.get_user_data_dir()) / 'liquid-drop-hub')
        self._win_w, self._win_h, self._handle_rect = compute_window_geometry(self._edge)
        self._zone_watch = self._zone_timeout = 0
        self._zone_active = False
        self._collapse_after = 0
        self._region_idle = 0
        self._closed = False
        self._thumb_epoch = 0
        self._thumb_cache = {}
        self._thumb_queue = []
        self._thumb_busy = False
        self._checking = False
        self._duplicates = set()
        self._expanded = False
        self._pinned = False
        self._collection = set()
        self._menu_open = False
        self._dialog_open = False
        self._drag_over = False
        self._drag_out_active = False
        self._pointer_in_drawer = False
        self._handle_pressing = False
        self._handle_dragging = False
        self._handle_press_xy = (0.0, 0.0)
        self._hover_expand_id = 0
        self._collapse_timer_id = 0
        self._status_timer_id = 0
        self._surface_layout_sig = 0
        self._lan_proc: Optional[subprocess.Popen] = None
        self._lan_url = ''

        self._dnd = DropHubDndController(
            is_dragging_out=lambda: self._drag_out_active,
            on_drag_hover=self._on_dnd_hover,
            on_drop_paths=self._on_drop_paths,
            on_drop_image_bytes=self._on_drop_image_bytes,
            on_drop_text=self._on_drop_text,
            get_drag_items=self._drag_items,
            on_drag_out_state=self._on_drag_out_state,
            cached_thumb=lambda path: next((v for k, v in reversed(self._thumb_cache.items())
                                           if k[0] == path), None),
        )

        self.set_decorated(False)
        self.set_resizable(False)
        self.set_default_size(self._win_w, self._win_h)
        self.set_size_request(self._win_w, self._win_h)
        self.add_css_class('hub-window')

        self._build_ui()
        self._bind_settings()
        self.connect('realize', self._on_realized)
        self.connect('map', lambda *_a: self._queue_input_region())
        self.connect('notify::default-width', lambda *_a: self._queue_input_region())
        self.connect('close-request', lambda *_a: (self.cleanup(), False)[1])

    def _on_realized(self, *_args) -> None:
        surface = self.get_surface()
        if surface and not self._surface_layout_sig:
            try:
                self._surface_layout_sig = surface.connect('layout', lambda *_a: self._update_input_region())
            except Exception:
                self._surface_layout_sig = 0
        self._update_input_region()
        self._queue_input_region()

    def _resolve_edge(self, override: Optional[str]) -> str:
        if override in ('right', 'left', 'top'):
            return override
        if self._settings:
            val = self._settings.get_string('drop-hub-edge')
            if val in ('right', 'left', 'top'):
                return val
        return 'right'

    def _bind_settings(self) -> None:
        if not self._settings:
            return
        for key in ('drop-hub-edge', 'drop-hub-compact', 'drop-hub-hover', 'drop-hub-delay'):
            self._settings.connect('changed::' + key, self._on_settings_changed)
        self._settings.connect('changed::drop-hub-auto-remove', self._on_settings_changed)
        self._settings.connect('changed::island-enable-lan-share', self._on_settings_changed)

    def _on_settings_changed(self, _settings, key: str) -> None:
        if self._closed:
            return
        if key == 'drop-hub-edge':
            next_edge = self._resolve_edge(None)
            if next_edge != self._edge:
                self._apply_edge_layout(next_edge)
        elif key == 'drop-hub-compact':
            self._sync_handle_visibility_mode()
        elif key in ('drop-hub-hover', 'drop-hub-delay'):
            self._on_handle_leave()
        elif key == 'drop-hub-auto-remove':
            self._auto_remove = self._settings.get_boolean('drop-hub-auto-remove')
        elif key == 'island-enable-lan-share':
            self._lan_share_enabled = self._settings.get_boolean('island-enable-lan-share')
            if not self._lan_share_enabled:
                self._stop_lan_share()
            self._rebuild_list()

    def _sync_drawer_margins(self) -> None:
        if self._edge == 'top':
            self._drawer.set_margin_top(0)
            self._drawer.set_margin_start(10)
            self._drawer.set_margin_end(10)
            self._drawer.set_margin_bottom(14)
        elif self._edge == 'left':
            self._drawer.set_margin_top(10)
            self._drawer.set_margin_start(0)
            self._drawer.set_margin_end(14)
            self._drawer.set_margin_bottom(10)
        else:
            self._drawer.set_margin_top(10)
            self._drawer.set_margin_start(14)
            self._drawer.set_margin_end(0)
            self._drawer.set_margin_bottom(10)

    def _apply_edge_layout(self, edge: str) -> None:
        self._edge = edge
        self._win_w, self._win_h, self._handle_rect = compute_window_geometry(edge)
        self.set_default_size(self._win_w, self._win_h)
        self.set_size_request(self._win_w, self._win_h)
        self._overlay.set_size_request(self._win_w, self._win_h)
        self._sync_drawer_margins()
        self._sync_transition()

        for cls in ('edge-right', 'edge-left', 'edge-top'):
            self._handle.remove_css_class(cls)
            self._drawer.remove_css_class(cls)
        self._handle.add_css_class(f'edge-{edge}')
        self._drawer.add_css_class(f'edge-{edge}')
        if edge in ('left', 'right'):
            self._handle_inner.set_orientation(Gtk.Orientation.VERTICAL)
            self._handle.set_halign(Gtk.Align.END if edge == 'right' else Gtk.Align.START)
            self._handle.set_valign(Gtk.Align.CENTER)
            self._handle_grip.set_size_request(4, 42)
            self._handle_title.set_visible(False)
            self._handle_ico.set_visible(True)
        else:
            self._handle_inner.set_orientation(Gtk.Orientation.HORIZONTAL)
            self._handle.set_halign(Gtk.Align.CENTER)
            self._handle.set_valign(Gtk.Align.START)
            self._handle_grip.set_size_request(36, 4)
            self._handle_title.set_visible(True)
            self._handle_ico.set_visible(True)

        self._collapse_btn.set_icon_name(
            'go-next-symbolic' if edge == 'right' else ('go-previous-symbolic' if edge == 'left' else 'go-up-symbolic')
        )
        self._sync_handle_visibility_mode()
        self._update_input_region()
        self._queue_input_region()

    def _build_ui(self) -> None:
        overlay = Gtk.Overlay()
        overlay.set_size_request(self._win_w, self._win_h)
        self._overlay = overlay
        self._dnd.attach_drop_target(overlay)
        self.set_child(overlay)

        # 1) Expanded drawer container (docked flush against the active edge when expanded)
        self._drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._drawer.add_css_class('hub-drawer')
        self._drawer.add_css_class(f'edge-{self._edge}')
        self._drawer.set_hexpand(True)
        self._drawer.set_vexpand(True)
        self._sync_drawer_margins()

        self._status_lbl = Gtk.Label(label='', xalign=0)
        self._status_lbl.add_css_class('hub-status')
        self._status_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._status_lbl.set_visible(False)
        self._drawer.append(self._status_lbl)
        self._rows = []
        self._search = Gtk.SearchEntry(placeholder_text='搜索文件、文字或来源')
        self._search.connect('changed', lambda *_: self._filter_rows())
        self._search.set_hexpand(True)
        controls = Gtk.Box(spacing=4)
        self._kind = Gtk.DropDown.new_from_strings(['全部','固定','图片','文件','目录','文本','重复','本次收集'])
        self._kind.connect('notify::selected', self._change_filter)
        controls.append(self._kind)
        controls.append(self._search)
        self._controls = controls
        controls.set_visible(False)
        self._drawer.append(controls)

        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_vexpand(True)
        self._list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._scroll.set_child(self._list_box)
        self._grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE,
                                 homogeneous=True, column_spacing=4, row_spacing=5,
                                 valign=Gtk.Align.START, hexpand=True)
        self._grid.add_css_class('hub-grid')
        self._grid.set_activate_on_single_click(False)
        self._drawer.append(self._scroll)

        # Only show the group drag handle when more than one tile is visible.
        self._batch_drag_lbl = Gtk.Label(label='按住拖出全部 (0)')
        self._batch_drag_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._batch_drag_pill.add_css_class('hub-drag-pill')
        self._batch_drag_pill.set_halign(Gtk.Align.FILL)
        self._batch_drag_pill.set_cursor_from_name('grab')
        self._stack = Gtk.Overlay(halign=Gtk.Align.END, hexpand=True, can_target=False)
        self._stack.set_child(Gtk.Box())
        self._stack.set_size_request(54, 28)
        self._stack_icons = []
        for index in (2, 1, 0):
            icon = Gtk.Image(pixel_size=18, halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
            icon.set_margin_start(index * 13)
            icon.add_css_class('hub-stack-tile')
            self._stack.add_overlay(icon)
            self._stack_icons.insert(0, icon)
        self._stack_paths = {}
        self._batch_drag_lbl.set_hexpand(True)
        self._batch_drag_lbl.set_halign(Gtk.Align.START)
        self._batch_drag_pill.append(self._stack)
        self._batch_drag_pill.append(self._batch_drag_lbl)
        self._batch_drag_pill.set_tooltip_text('按住拖向任意应用（文件管理器 / 聊天软件 / 浏览器）')
        self._dnd.attach_drag_source(self._batch_drag_pill, anchor_id=None)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._heading = Gtk.Label(label='中转站', xalign=0, css_classes=['hub-head-title'])
        self._count_badge = Gtk.Label(label='0', valign=Gtk.Align.CENTER, css_classes=['hub-badge'])
        header.append(self._heading)
        header.append(self._count_badge)
        header.append(Gtk.Box(hexpand=True))

        def tool(icon, hint, callback):
            button = Gtk.Button(icon_name=icon, tooltip_text=hint, css_classes=['hub-icon-btn'])
            button.connect('clicked', callback)
            header.append(button)
            return button

        tool('list-add-symbolic', '添加文件', self._on_pick_files)
        tool('system-search-symbolic', '搜索与筛选  Ctrl+F',
             lambda *_: self._show_search(not controls.get_visible()))
        self._pin_btn = tool('view-pin-symbolic', '连续收集 · 保持展开', self._on_toggle_pin)
        actions = Gtk.MenuButton(icon_name='view-more-symbolic', tooltip_text='批量操作',
                                 css_classes=['hub-head-menu'])
        pop, box = self._make_menu(actions)
        self._select_all_btn = self._action(pop, box, '全选当前列表', self._on_toggle_select_all)
        self._action(pop, box, '打包为 ZIP', self._on_zip_clicked)
        self._share_btn = self._action(pop, box, '局域网快传', self._on_lan_share_clicked)
        self._action(pop, box, '移除未固定项', self._on_clear_clicked, True)
        header.append(actions)
        self._collapse_btn = tool({'right':'go-next-symbolic', 'left':'go-previous-symbolic',
                                  'top':'go-up-symbolic'}[self._edge], '收起到屏幕边缘',
                                  lambda *_: self.set_expanded(False))
        self._drawer.prepend(header)
        self._drawer.append(self._batch_drag_pill)

        drawer_motion = Gtk.EventControllerMotion()
        drawer_motion.connect('enter', self._on_drawer_enter)
        drawer_motion.connect('leave', self._on_drawer_leave)
        self._reveal = Gtk.Revealer(hexpand=True, vexpand=True)
        self._reveal.set_child(self._drawer)
        self._reveal.add_controller(drawer_motion)
        overlay.set_child(self._reveal)
        self._sync_transition()
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._on_key)
        self.add_controller(keys)

        # 2) Persistent Huawei SuperHub-style Edge Tab (ALWAYS visible so Wayland DnD never loses its target)
        _, _, (_, _, hw, hh) = compute_window_geometry(self._edge)
        self._handle = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self._handle.add_css_class('hub-handle')
        self._handle.add_css_class(f'edge-{self._edge}')
        self._handle.set_size_request(hw, hh)
        if self._edge == 'right':
            self._handle.set_halign(Gtk.Align.END)
            self._handle.set_valign(Gtk.Align.CENTER)
        elif self._edge == 'left':
            self._handle.set_halign(Gtk.Align.START)
            self._handle.set_valign(Gtk.Align.CENTER)
        else:
            self._handle.set_halign(Gtk.Align.CENTER)
            self._handle.set_valign(Gtk.Align.START)

        inner = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL if self._edge in ('left', 'right') else Gtk.Orientation.HORIZONTAL,
            spacing=6,
        )
        inner.set_halign(Gtk.Align.CENTER)
        inner.set_valign(Gtk.Align.CENTER)
        inner.set_hexpand(True)
        inner.set_vexpand(True)
        self._handle_inner = inner

        self._handle_ico = Gtk.Image.new_from_icon_name('folder-download-symbolic')
        self._handle_ico.set_pixel_size(18)

        self._handle_title = Gtk.Label(label='中转站')
        self._handle_title.add_css_class('hub-handle-title')
        self._handle_title.set_visible(self._edge == 'top')

        grip = Gtk.Box()
        grip.add_css_class('hub-handle-grip')
        grip.set_halign(Gtk.Align.CENTER)
        grip.set_valign(Gtk.Align.CENTER)
        self._handle_grip = grip
        if self._edge in ('left', 'right'):
            grip.set_size_request(4, 42)
        else:
            grip.set_size_request(36, 4)

        self._handle_count = Gtk.Label(label='')
        self._handle_count.add_css_class('hub-handle-count')
        self._handle_count.set_halign(Gtk.Align.CENTER)
        self._handle_count.set_valign(Gtk.Align.CENTER)
        self._handle_count.set_visible(False)

        inner.append(self._handle_ico)
        inner.append(self._handle_title)
        inner.append(grip)
        inner.append(self._handle_count)
        self._handle.append(inner)

        self._handle.set_tooltip_text('点击展开 · 拖动调整吸附位置')
        self._handle.set_cursor_from_name('grab')

        handle_drag = Gtk.GestureDrag()
        handle_drag.set_button(1)
        handle_drag.connect('drag-begin', self._on_handle_drag_begin)
        handle_drag.connect('drag-update', self._on_handle_drag_update)
        handle_drag.connect('drag-end', self._on_handle_drag_end)
        handle_drag.connect('cancel', self._on_handle_drag_cancel)
        self._handle.add_controller(handle_drag)

        handle_motion = Gtk.EventControllerMotion()
        handle_motion.connect('enter', self._on_handle_enter)
        handle_motion.connect('leave', self._on_handle_leave)
        self._handle.add_controller(handle_motion)

        overlay.add_overlay(self._handle)
        self._rebuild_list()

    def _make_menu(self, button):
        pop = Gtk.Popover(autohide=True, has_arrow=False)
        pop.add_css_class('hub-popover')
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        pop.set_child(box)
        button.set_popover(pop)
        def opened(*_):
            self._menu_open = True
            self._cancel_collapse_timer()
        def closed(*_):
            self._menu_open = False
            if not self._closed and self._expanded and not self._pointer_in_drawer:
                self._schedule_collapse(500)
        pop.connect('show', opened)
        pop.connect('closed', closed)
        return pop, box

    @staticmethod
    def _action(pop, box, label, callback, remove=False):
        button = Gtk.Button(label=label)
        if remove:
            button.add_css_class('remove')
        def run(*_):
            pop.popdown()
            callback()
        button.connect('clicked', run)
        box.append(button)
        return button

    def _show_search(self, enabled):
        self._controls.set_visible(enabled)
        if enabled:
            self._search.grab_focus()
        else:
            self._reset_filter()

    def _sync_transition(self):
        columns = 5 if self._edge == 'top' else 4
        self._grid.set_min_children_per_line(1)
        self._grid.set_max_children_per_line(columns)
        self._grid.set_min_children_per_line(columns)
        direction = {'left': Gtk.RevealerTransitionType.SLIDE_RIGHT,
                     'right': Gtk.RevealerTransitionType.SLIDE_LEFT,
                     'top': Gtk.RevealerTransitionType.SLIDE_DOWN}
        self._reveal.set_transition_type(direction[self._edge])

    def _on_key(self, _controller, key, _code, state):
        if not self._expanded:
            return False
        if key == Gdk.KEY_Escape:
            if self._menu_open:
                return False
            if self._controls.get_visible() or self._search.get_text() or self._kind.get_selected():
                self._show_search(False)
            else:
                self.set_expanded(False)
            return True
        if key in (Gdk.KEY_f, Gdk.KEY_F) and state & Gdk.ModifierType.CONTROL_MASK:
            self._show_search(True)
            return True
        return False

    def _is_idle_ghost(self) -> bool:
        return (
            not self._expanded
            and not self._drag_over
            and (not self.store.items or (self._settings and self._settings.get_boolean("drop-hub-compact")))
        )

    def _sync_handle_visibility_mode(self) -> None:
        idle_ghost = self._is_idle_ghost()
        _, _, (_, _, hw, hh) = compute_window_geometry(self._edge)
        if idle_ghost:
            self._handle.add_css_class('idle-ghost')
            self._handle_inner.set_visible(True)
            self._handle_ico.set_visible(False)
            self._handle_title.set_visible(False)
            self._handle_count.set_visible(False)
            if self._edge == 'top':
                self._handle_grip.set_size_request(40, 2)
                self._handle.set_size_request(IDLE_STRIP_LEN_TOP, IDLE_STRIP_THICK)
            else:
                self._handle_grip.set_size_request(2, 40)
                self._handle.set_size_request(IDLE_STRIP_THICK, IDLE_STRIP_LEN_SIDE)
        else:
            self._handle.remove_css_class('idle-ghost')
            self._handle_inner.set_visible(True)
            self._handle_ico.set_visible(True)
            self._handle_title.set_visible(self._edge == 'top')
            self._handle_count.set_visible(len(self.store.items) > 0)
            if self._edge == 'top':
                self._handle_grip.set_size_request(36, 4)
            else:
                self._handle_grip.set_size_request(4, 42)
            self._handle.set_size_request(hw, hh)
        self._handle.set_visible(not self._expanded)
        self._sync_handle_preview()
        self._queue_input_region()

    def _sync_handle_preview(self):
        if not self.store.items or self._is_idle_ghost() or self._expanded:
            self._handle_ico.set_from_icon_name('folder-download-symbolic')
            return
        latest = max(self.store.items, key=lambda item: item.added_at)
        if latest.kind == 'image':
            thumb = next((v for k, v in reversed(self._thumb_cache.items()) if k[0] == latest.path), None)
            if thumb is not None:
                self._handle_ico.set_from_paintable(Gdk.Texture.new_for_pixbuf(thumb))
                return
        icons = {'image':'image-x-generic-symbolic', 'folder':'folder-symbolic',
                 'text':'insert-text-symbolic', 'file':'text-x-generic-symbolic'}
        self._handle_ico.set_from_icon_name(icons.get(latest.kind, 'folder-download-symbolic'))

    def watch_drag_channel(self):
        self._zone_watch = GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT,
            GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self._read_zone)

    def _read_zone(self, _fd, condition):
        try:
            data = os.read(0, 128) if condition & GLib.IO_IN else b''
        except OSError:
            data = b''
        self._set_zone(bool(data and data[-1] == 1))
        if not data:
            self._zone_watch = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _set_zone(self, active):
        if self._zone_timeout:
            GLib.source_remove(self._zone_timeout)
            self._zone_timeout = 0
        self._zone_active = active and not self._drag_out_active
        if self._zone_active:
            self._on_handle_leave()
            self._zone_timeout = GLib.timeout_add_seconds(45, self._expire_zone)
            self._handle.add_css_class('armed')
        else:
            self._handle.remove_css_class('armed')
        self._update_input_region()

    def _expire_zone(self):
        self._zone_timeout = 0
        self._set_zone(False)
        return GLib.SOURCE_REMOVE

    def _on_dnd_hover(self, active: bool) -> None:
        if active:
            self._collapse_after = 0
            self._drag_over = True
            self._cancel_collapse_timer()
            self.set_expanded(True)
            self._sync_handle_visibility_mode()
            self._drawer.add_css_class('dropping')
            self._handle.add_css_class('dropping')
            self._set_status('松开暂存 · 文件保留在原位置', 0)
        else:
            self._drag_over = False
            self._drawer.remove_css_class('dropping')
            self._handle.remove_css_class('dropping')
            if not self._status_timer_id:
                self._status_lbl.set_visible(False)
            self._sync_handle_visibility_mode()
            if not self._pointer_in_drawer and not self._collapse_timer_id:
                self._schedule_collapse(DND_LEAVE_COLLAPSE_MS)

    def _record_drop(self, paths=(), item=None):
        if not self._pinned:
            self._reset_filter()
            return
        if item:
            self._collection.add(item.id)
        else:
            resolved = {os.path.realpath(p) for p in paths if p and chr(0) not in p}
            self._collection.update(i.id for i in self.store.items if i.path in resolved)
        self._collection.intersection_update(i.id for i in self.store.items)
        self._search.set_text('')
        self._kind.set_selected(7)
        self._filter_rows()

    def _on_drop_paths(self, paths: list[str]) -> int:
        added = self.store.add_paths(paths)
        if added > 0:
            self._record_drop(paths)
            self._rebuild_list()
            self.set_expanded(True)
            overflow = self.store.last_overflow
            self._set_status(f'已暂存 {added} 项' + (f' · 容量限制，{overflow} 项未保留' if overflow else ''), 3600)
            self._hold_open(DROP_SUCCESS_COLLAPSE_MS)
            return added
        real_set = set()
        for raw in paths:
            try:
                real_set.add(os.path.realpath(str(raw)))
            except (OSError, ValueError):
                pass
        if any(it.path in real_set for it in self.store.items):
            self._record_drop(paths)
            self.set_expanded(True)
            self._set_status('该文件已在中转站中 · 可直接拖往其他应用', 2600)
            self._hold_open(DROP_DUP_COLLAPSE_MS)
            return 1
        return 0

    def _on_drop_image_bytes(self, data: bytes) -> int:
        item = self.store.add_temp_image_bytes(data)
        if not item:
            return 0
        self._record_drop(item=item)
        self._rebuild_list()
        self.set_expanded(True)
        self._set_status('已接收无路径图片 · 临时保存供拖出', 3600)
        self._hold_open(DROP_SUCCESS_COLLAPSE_MS)
        return 1

    def _on_drop_text(self, text: str) -> int:
        item = self.store.add_text(text)
        if not item:
            return 0
        self._record_drop(item=item)
        self._rebuild_list()
        self.set_expanded(True)
        self._set_status('已存入文本片段 · 可直接拖往其他应用', 3600)
        self._hold_open(DROP_SUCCESS_COLLAPSE_MS)
        return 1

    def _on_drag_out_state(self, active: bool, ids: list[str], cancelled: bool) -> None:
        self._drag_out_active = active
        if active:
            self._cancel_collapse_timer()
            self._set_zone(False)
            self._drawer.add_css_class('sending')
            self._batch_drag_lbl.set_text(f'正在拖出  ·  {len(ids)} 项')
            return
        self._drawer.remove_css_class('sending')
        self._sync_selection()
        if cancelled:
            self._set_status('已取消拖放 · 暂存项已保留')
        mixed = len({i.kind == 'text' for i in self.store.items if i.id in ids}) > 1
        if not cancelled and mixed and self._auto_remove:
            self._set_status('文件与文字混合拖放 · 已保留暂存项')
        if not cancelled and not mixed and self._auto_remove and ids:
            self.store.remove_ids([i.id for i in self.store.items if i.id in ids and not i.pinned], keep_temp_until_cleanup=True)
            self._rebuild_list()
        self._hold_open(1600 if cancelled else DRAG_OUT_COLLAPSE_MS)
        if not self._pointer_in_drawer:
            self._schedule_collapse(DRAG_OUT_COLLAPSE_MS)

    def _on_handle_drag_begin(self, _gesture: Gtk.GestureDrag, start_x: float, start_y: float) -> None:
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
            self._hover_expand_id = 0
        self._handle.set_cursor_from_name('grabbing')
        self._handle_pressing = True
        self._handle_dragging = False
        self._handle_press_xy = (float(start_x), float(start_y))

    def _on_handle_drag_update(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        if self._handle_dragging or self._expanded:
            return
        if abs(offset_x) < 6 and abs(offset_y) < 6:
            return
        self._handle_dragging = True
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
            self._hover_expand_id = 0
        self._cancel_collapse_timer()

        surface = self.get_surface()
        if surface is not None and hasattr(surface, 'begin_move'):
            sx, sy = self._handle_press_xy
            win_x, win_y = sx, sy
            ok, bounds = self._handle.compute_bounds(self)
            if ok:
                win_x = float(bounds.get_x() + sx)
                win_y = float(bounds.get_y() + sy)
            seq = gesture.get_current_sequence()
            event = gesture.get_last_event(seq) if seq is not None else None
            device = gesture.get_device() or (event.get_device() if event else None)
            ts = int(event.get_time()) if event else Gdk.CURRENT_TIME
            if device is not None:
                try:
                    surface.begin_move(device, 1, win_x, win_y, ts)
                except Exception:
                    pass
        gesture.reset()

    def _on_handle_drag_end(self, _gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        was_click = not self._handle_dragging and abs(offset_x) < 6 and abs(offset_y) < 6
        self._handle.set_cursor_from_name('grab')
        self._handle_pressing = False
        self._handle_dragging = False
        if was_click:
            self.set_expanded(not self._expanded)

    def _on_handle_drag_cancel(self, *_args) -> None:
        self._handle.set_cursor_from_name('grab')
        self._handle_pressing = False
        self._handle_dragging = False

    def _on_handle_enter(self, *_args) -> None:
        if self._zone_active or self._handle_pressing or self._handle_dragging:
            return
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
        if not self._expanded:
            self._hover_expand_id = 0
            if self._settings and not self._settings.get_boolean('drop-hub-hover'):
                return
            delay = self._settings.get_int('drop-hub-delay') if self._settings else HOVER_DELAY_MS
            self._hover_expand_id = GLib.timeout_add(delay, self._finish_hover_expand)
        else:
            self._cancel_collapse_timer()

    def _on_handle_leave(self, *_args) -> None:
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
            self._hover_expand_id = 0

    def _finish_hover_expand(self) -> bool:
        self._hover_expand_id = 0
        self.set_expanded(True)
        return GLib.SOURCE_REMOVE

    def _on_drawer_enter(self, *_args) -> None:
        self._pointer_in_drawer = True
        self._cancel_collapse_timer()

    def _on_drawer_leave(self, *_args) -> None:
        self._pointer_in_drawer = False
        if self._expanded:
            self._schedule_collapse(DRAWER_LEAVE_COLLAPSE_MS)

    def _cancel_collapse_timer(self) -> None:
        if self._collapse_timer_id:
            GLib.source_remove(self._collapse_timer_id)
            self._collapse_timer_id = 0

    def _hold_open(self, delay_ms):
        self._collapse_after = GLib.get_monotonic_time() // 1000 + delay_ms

    def _schedule_collapse(self, delay_ms: int) -> None:
        self._cancel_collapse_timer()
        if self._pinned or self._drag_over or self._drag_out_active or self._dialog_open or self._menu_open:
            return
        remaining = self._collapse_after - GLib.get_monotonic_time() // 1000
        self._collapse_timer_id = GLib.timeout_add(max(remaining, delay_ms), self._do_auto_collapse)

    def _do_auto_collapse(self) -> bool:
        self._collapse_timer_id = 0
        if not (self._pinned or self._drag_over or self._drag_out_active or self._dialog_open or self._menu_open):
            self.set_expanded(False)
        return GLib.SOURCE_REMOVE

    def _on_toggle_pin(self, *_args) -> None:
        self._pinned = not self._pinned
        if self._pinned:
            self._collection.clear()
            self._reset_filter()
            self._pin_btn.add_css_class('pinned')
            self._pin_btn.set_tooltip_text('退出连续收集')
            self._set_status('连续收集已开启 · 可从不同窗口依次拖入')
            self._cancel_collapse_timer()
        else:
            self._pin_btn.remove_css_class('pinned')
            self._pin_btn.set_tooltip_text('连续收集 · 仅显示本轮拖入内容，保持展开直到手动收起')
            self._set_status('')
        self._sync_handle_visibility_mode()

    def _reset_filter(self):
        self._kind.set_selected(0)
        self._search.set_text('')

    def _visible_ids(self):
        return {i.id for i, row in getattr(self, '_rows', []) if row.get_visible()}

    def _drag_items(self, anchor_id):
        return self.store.get_drag_items(anchor_id, self._visible_ids())

    def _sync_stack(self):
        self._stack_paths.clear()
        recent = stack_items(self._drag_items(None))
        for index, icon in enumerate(self._stack_icons):
            icon.set_visible(index < len(recent))
            if index >= len(recent):
                icon.clear()
                continue
            item = recent[index]
            icon.set_from_icon_name({'folder':'folder-symbolic', 'image':'image-x-generic-symbolic',
                                     'text':'insert-text-symbolic'}.get(item.kind, 'text-x-generic-symbolic'))
            if item.kind == 'image':
                self._stack_paths[item.path] = icon
                thumb = next((v for k,v in reversed(self._thumb_cache.items()) if k[0] == item.path), None)
                if thumb is not None:
                    icon.set_from_paintable(Gdk.Texture.new_for_pixbuf(thumb))

    def _sync_selection(self):
        visible = self._visible_ids()
        n = len(visible)
        selected = sum(i.selected for i in self.store.items if i.id in visible)
        self._sync_stack()
        self._batch_drag_pill.set_visible(n > 1)
        self._heading.set_text('本次收集' if self._kind.get_selected() == 7 else '中转站')
        self._select_all_btn.set_label('取消全选' if n and n == selected else '全选当前列表')
        group = '本次收集' if self._kind.get_selected() == 7 else '当前列表'
        self._batch_drag_lbl.set_text(f'拖出已选  ·  {selected} 项' if selected else f'拖出{group}  ·  {n} 项')
        self._select_all_btn.set_sensitive(n > 0)
        if n and n == selected:
            self._select_all_btn.add_css_class('active')
        else:
            self._select_all_btn.remove_css_class('active')
        self._count_badge.set_visible(bool(self.store.items))
        self._count_badge.set_text(f'已选 {selected}' if selected else str(n))

    def _on_toggle_select_all(self, *_args) -> None:
        visible = self._visible_ids()
        if not visible:
            return
        value = not all(i.selected for i in self.store.items if i.id in visible)
        for item, row in self._rows:
            if item.id in visible:
                item.selected = value
                row.get_child().get_child().set_active(value)
        self.store.save_state()
        self._sync_selection()

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
            self._hover_expand_id = 0
        self._cancel_collapse_timer()
        if not expanded:
            self._collapse_after = 0
            if self._pinned:
                self._on_toggle_pin()
        self._expanded = expanded
        # Keep the drop target stationary during native Wayland drag negotiation.
        animate = self.get_settings().get_property('gtk-enable-animations') and not self._drag_over
        self._reveal.set_transition_duration((175 if expanded else 135) if animate else 0)
        self._reveal.set_reveal_child(expanded)
        if expanded:
            ttl = self._settings.get_string('drop-hub-expiry') if self._settings else ''
            if self.store.expire_copies({'hour':1,'day':24,'week':168}.get(ttl,0)):
                self._rebuild_list()
            self._handle.set_visible(False)
            self._handle.remove_css_class('expanded')
            self._handle.set_cursor_from_name('grab')
        else:
            self._pointer_in_drawer = False
            self._drawer.remove_css_class('sending')
            self._handle.remove_css_class('expanded')
            self._handle.set_visible(True)
        self._sync_handle_visibility_mode()
        self._update_input_region()
        self.queue_draw()
        self._queue_input_region()

    def _idle_ghost_rect(self) -> tuple[int, int, int, int]:
        if self._edge == 'top':
            return (max(0, (self._win_w - IDLE_STRIP_LEN_TOP) // 2), 0, IDLE_STRIP_LEN_TOP, IDLE_STRIP_THICK)
        y = max(0, (self._win_h - IDLE_STRIP_LEN_SIDE) // 2)
        if self._edge == 'left':
            return (0, y, IDLE_STRIP_THICK, IDLE_STRIP_LEN_SIDE)
        return (max(0, self._win_w - IDLE_STRIP_THICK), y, IDLE_STRIP_THICK, IDLE_STRIP_LEN_SIDE)

    def _queue_input_region(self):
        if self._closed or self._region_idle:
            return
        def run():
            self._region_idle = 0
            return self._update_input_region()
        self._region_idle = GLib.idle_add(run)

    def _update_input_region(self) -> bool:
        if self._closed:
            return GLib.SOURCE_REMOVE
        surface = self.get_surface()
        if not surface:
            return GLib.SOURCE_REMOVE
        sw = max(self._win_w, int(surface.get_width() or 0))
        sh = max(self._win_h, int(surface.get_height() or 0))

        def widget_rect(w: Gtk.Widget) -> Optional[tuple[int, int, int, int]]:
            if not w.get_visible():
                return None
            ok, bounds = w.compute_bounds(self)
            if ok and bounds.get_width() > 1 and bounds.get_height() > 1:
                x1 = max(0, int(bounds.get_x()))
                y1 = max(0, int(bounds.get_y()))
                x2 = min(sw, int(bounds.get_x() + bounds.get_width() + 0.99))
                y2 = min(sh, int(bounds.get_y() + bounds.get_height() + 0.99))
                if x2 > x1 and y2 > y1:
                    return (x1, y1, x2 - x1, y2 - y1)
            return None

        rects: list[cairo.RectangleInt] = []
        if self._expanded:
            dr = widget_rect(self._reveal)
            if dr is not None:
                rects.append(cairo.RectangleInt(*dr))
            else:
                rects.append(cairo.RectangleInt(0, 0, sw, sh))
        else:
            hr = drag_zone(self._edge, sw, sh) if self._zone_active else widget_rect(self._handle)
            if hr is not None:
                rects.append(cairo.RectangleInt(*hr))
            else:
                fallback_rect = self._idle_ghost_rect() if self._is_idle_ghost() else self._handle_rect
                rects.append(cairo.RectangleInt(*fallback_rect))
        region = cairo.Region(rects) if len(rects) > 1 else cairo.Region(rects[0])
        try:
            surface.set_input_region(region)
        except Exception:
            pass
        return GLib.SOURCE_REMOVE

    def _set_status(self, text: str, duration_ms: int = 3200) -> None:
        if self._status_timer_id:
            GLib.source_remove(self._status_timer_id)
            self._status_timer_id = 0
        if not text:
            self._status_lbl.set_visible(False)
            return
        self._status_lbl.set_text(text)
        self._status_lbl.set_visible(True)
        if duration_ms > 0:
            self._status_timer_id = GLib.timeout_add(duration_ms, self._clear_status)

    def _clear_status(self) -> bool:
        self._status_timer_id = 0
        if not self._lan_url and not self._drag_over:
            self._status_lbl.set_visible(False)
        return GLib.SOURCE_REMOVE

    def _change_filter(self, *_):
        if self._kind.get_selected() != 6 or self._checking:
            self._filter_rows()
            return
        self._checking = True
        items = list(self.store.items)
        self._set_status('正在比较同大小文件…')
        def finish(ids):
            self._checking = False
            if not self._closed and self._kind.get_selected() == 6:
                self._duplicates = ids
                self._filter_rows()
                self._set_status(f'发现 {len(ids)} 个内容重复的文件，未自动删除')
            return GLib.SOURCE_REMOVE
        def check():
            GLib.idle_add(finish, duplicates(items))
        threading.Thread(target=check, daemon=True).start()

    def _filter_rows(self):
        query = self._search.get_text().strip().casefold()
        for item, row in getattr(self, '_rows', []):
            kind = ('','pin','image','file','folder','text','dup','session')[self._kind.get_selected()]
            match = not kind or (item.pinned if kind == 'pin' else item.kind == kind)
            if kind == 'session':
                match = item.id in self._collection
            if kind == 'dup':
                match = item.id in self._duplicates
            row.set_visible(match and query in (item.title+' '+item.source_dir+' '+item.text).casefold())

        if self._rows:
            self._no_match.set_visible(not self._visible_ids())
        self._sync_selection()

    def _rebuild_list(self) -> None:
        self._collection.intersection_update(i.id for i in self.store.items)
        self._rows = []
        self._thumb_epoch += 1
        self._thumb_queue.clear()
        while (child := self._grid.get_first_child()) is not None:
            self._grid.remove(child)
        while (child := self._list_box.get_first_child()) is not None:
            self._list_box.remove(child)

        items = self.store.items
        count = len(items)
        self._count_badge.set_text(str(count))
        if count > 0:
            self._handle.add_css_class('has-items')
            self._handle_count.set_text(str(count))
            self._handle_count.set_visible(True)
        else:
            self._handle.remove_css_class('has-items')
            self._handle_count.set_visible(False)

        if not count:
            self._sync_selection()
        self._share_btn.set_visible(self._lan_share_enabled)
        self._share_btn.set_label('停止快传' if self._lan_proc else '局域网快传')
        self._sync_handle_visibility_mode()
        if not self._expanded:
            self._queue_input_region()

        if count == 0:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty.add_css_class('hub-empty-box')
            empty.set_valign(Gtk.Align.CENTER)
            empty.set_vexpand(True)
            ico = Gtk.Image.new_from_icon_name('folder-download-symbolic')
            ico.set_pixel_size(44)
            ico.add_css_class('hub-empty-icon')
            t1 = Gtk.Label(label='拖到这里暂存')
            t1.add_css_class('hub-empty-title')
            t2 = Gtk.Label(label='文件、图片或文字')
            t2.add_css_class('hub-empty-sub')
            empty.append(ico)
            empty.append(t1)
            empty.append(t2)
            self._list_box.append(empty)
            return

        self._list_box.append(self._grid)
        for item in items:
            row = self._make_item_tile(item)
            self._rows.append((item,row))
            self._grid.append(row)
        self._no_match = Gtk.Label(label='没有匹配项 · 按 Esc 重置筛选', vexpand=True)
        self._no_match.add_css_class('hub-empty-sub')
        self._list_box.append(self._no_match)
        self._filter_rows()

    def _make_item_tile(self, item: HubItem) -> Gtk.Widget:
        row = Gtk.FlowBoxChild(focusable=False)
        tile = Gtk.Overlay()
        row.set_child(tile)
        tile.add_css_class('hub-cell')
        button = Gtk.ToggleButton(active=item.selected)
        button.add_css_class('hub-tile')
        details = format_size(item.size_bytes, item.is_dir, item.kind)
        if item.source_dir:
            details += ' · ' + item.source_dir
        button.set_tooltip_text(item.title + '\n' + details)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        content.append(self._make_item_thumb(item))
        name = Gtk.Label(label=item.title, ellipsize=Pango.EllipsizeMode.MIDDLE,
                         max_width_chars=10, width_chars=1, single_line_mode=True)
        content.append(name)
        button.set_child(content)
        tile.set_child(button)
        check = Gtk.Image.new_from_icon_name('object-select-symbolic')
        check.set_pixel_size(12)
        check.add_css_class('hub-check')
        check.set_halign(Gtk.Align.START)
        check.set_valign(Gtk.Align.START)
        check.set_margin_top(4)
        check.set_margin_start(4)
        check.set_can_target(False)
        tile.add_overlay(check)
        def paint():
            check.set_visible(button.get_active())
            if button.get_active():
                tile.add_css_class('selected')
            else:
                tile.remove_css_class('selected')
        def toggle(*_):
            paint()
            if item.selected != button.get_active():
                self._on_item_toggled(item.id, button.get_active())
        paint()
        button.connect('toggled', toggle)
        if item.pinned:
            star = Gtk.Image.new_from_icon_name('starred-symbolic')
            star.set_pixel_size(13)
            star.add_css_class('hub-star')
            star.set_halign(Gtk.Align.END)
            star.set_valign(Gtk.Align.CENTER)
            star.set_can_target(False)
            tile.add_overlay(star)

        more = Gtk.MenuButton(icon_name='view-more-symbolic', tooltip_text='文件操作',
                              halign=Gtk.Align.END, valign=Gtk.Align.START)
        more.add_css_class('hub-more')
        tile.add_overlay(more)
        more.set_create_popup_func(lambda menu, *_: self._item_menu(menu, item))
        right = Gtk.GestureClick(button=3)
        right.connect('pressed', lambda *_: more.popup())
        button.add_controller(right)
        source = self._dnd.attach_drag_source(button, anchor_id=item.id)
        source.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        return row

    def _item_menu(self, more, item):
        pop, box = self._make_menu(more)
        if item.kind in ('image', 'text') or item.path.lower().endswith(('.txt', '.md', '.log')):
            self._action(pop, box, '预览', lambda: self._preview_item(item))
        if item.path:
            self._action(pop, box, '打开', lambda: self._open_path(item.path))
            self._action(pop, box, '打开所在文件夹', lambda: self._reveal_path(item.path))
            self._action(pop, box, '复制路径', lambda: self._copy_path(item.path))
        self._action(pop, box, '取消固定' if item.pinned else '固定', lambda: self._toggle_item_pin(item.id))
        self._action(pop, box, '移出中转站', lambda: self._on_remove_item(item.id), True)

    def _make_item_thumb(self, item: HubItem) -> Gtk.Widget:
        if item.is_dir:
            img = Gtk.Image.new_from_icon_name('folder')
        elif item.kind == 'text':
            img = Gtk.Image.new_from_icon_name('accessories-text-editor')
        else:
            mime, _ = Gio.content_type_guess(item.title, None)
            img = Gtk.Image.new_from_gicon(Gio.content_type_get_icon(mime))
        img.set_pixel_size(48)
        img.set_size_request(48, 48)
        img.set_halign(Gtk.Align.CENTER)
        if item.kind == 'image' and item.path:
            self._thumb_queue.append((self._thumb_epoch, item.path, img))
            self._next_thumb()
        return img

    def _next_thumb(self):
        if self._closed or self._thumb_busy or not self._thumb_queue:
            return
        epoch, path, img = self._thumb_queue.pop(0)
        self._thumb_busy = True

        def finish(key, pixbuf):
            self._thumb_busy = False
            if self._closed:
                return GLib.SOURCE_REMOVE
            if epoch == self._thumb_epoch and pixbuf is not None:
                if len(self._thumb_cache) >= 32 and key not in self._thumb_cache:
                    self._thumb_cache.pop(next(iter(self._thumb_cache)))
                self._thumb_cache[key] = pixbuf
                texture = Gdk.Texture.new_for_pixbuf(pixbuf)
                img.set_from_paintable(texture)
                if path in self._stack_paths:
                    self._stack_paths[path].set_from_paintable(texture)
                if self.store.items and max(self.store.items, key=lambda i:i.added_at).path == path:
                    self._sync_handle_preview()
            self._next_thumb()
            return GLib.SOURCE_REMOVE

        def load():
            key = pixbuf = None
            try:
                info = os.stat(path)
                key = (path, info.st_mtime_ns, info.st_size)
                pixbuf = self._thumb_cache.get(key)
                if pixbuf is None and os.path.isfile(path):
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 64, 64, True)
            except (OSError, GLib.Error):
                pass
            finally:
                GLib.idle_add(finish, key, pixbuf)

        threading.Thread(target=load, daemon=True).start()

    def _on_item_toggled(self, item_id: str, active: bool) -> None:
        self.store.set_selected(item_id, active)
        self._sync_selection()

    def _toggle_item_pin(self, uid):
        if self.store.toggle_pin(uid):
            self._rebuild_list()
        else:
            self._set_status('需保留一个接收位置')

    def _copy_path(self, path):
        self.get_clipboard().set(path)
        self._set_status('已复制路径')

    def _preview_item(self, item):
        if item.path.lower().endswith('.pdf'):
            self._open_path(item.path)
            return
        win = Gtk.Window(title=item.title, transient_for=self, default_width=520, default_height=380)
        if item.kind == 'image':
            picture = Gtk.Picture()
            win.set_child(picture)
            def show(pixbuf):
                if pixbuf:
                    picture.set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))
                else:
                    win.set_child(Gtk.Label(label='图片不可用'))
                return GLib.SOURCE_REMOVE
            def load():
                try:
                    image = GdkPixbuf.Pixbuf.new_from_file_at_scale(item.path, 1024, 768, True)
                except GLib.Error:
                    image = None
                GLib.idle_add(show, image)
            threading.Thread(target=load, daemon=True).start()
        else:
            view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            win.set_child(Gtk.ScrolledWindow(child=view))
            if item.text:
                view.get_buffer().set_text(item.text)
            else:
                buffer = view.get_buffer()
                def read():
                    try:
                        with open(item.path,'rb') as stream:
                            data = stream.read(32768).decode('utf-8','replace')
                    except OSError as error:
                        data = str(error)
                    GLib.idle_add(buffer.set_text, data)
                threading.Thread(target=read, daemon=True).start()
        win.present()

    def _on_remove_item(self, item_id: str) -> None:
        self.store.remove_ids([item_id])
        self._rebuild_list()

    def _on_clear_clicked(self, *_args) -> None:
        self._stop_lan_share()
        visible = self._visible_ids()
        self.store.remove_ids([i.id for i in self.store.items if i.id in visible and not i.pinned])
        self._rebuild_list()

    def _on_pick_files(self, *_args) -> None:
        self._dialog_open = True
        self._cancel_collapse_timer()
        dialog = Gtk.FileDialog(title='选择文件存入中转站')
        dialog.open_multiple(self, None, self._on_pick_files_finish)

    def _on_pick_files_finish(self, dialog, res) -> None:
        self._dialog_open = False
        try:
            files = dialog.open_multiple_finish(res)
            paths = [files.get_item(i).get_path() for i in range(files.get_n_items())]
            added = self.store.add_paths([p for p in paths if p])
            if added:
                self._record_drop(paths)
            self._rebuild_list()
            if added:
                self._set_status(f'已加入 {added} 个文件 · 直接拖向其他应用即可')
        except Exception:
            pass
        if not self._pointer_in_drawer:
            self._schedule_collapse(PICK_FILES_COLLAPSE_MS)

    def _reveal_path(self, path: str) -> None:
        reveal_file(path, lambda message: None if self._closed else self._set_status(message))

    def _open_path(self, path: str) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri_async(Gio.File.new_for_path(path).get_uri(), None, None, None)
        except Exception:
            pass

    def _on_zip_clicked(self, *_args) -> None:
        items = list(self._drag_items(None))
        if not items:
            self._set_status('中转站暂无可打包内容')
            return
        downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home())
        if getattr(self, '_zip_busy', False):
            return
        self._zip_busy = True
        self._set_status('正在后台安全打包 ZIP…', 0)

        def worker():
            out_path = None
            skipped = []
            try:
                out_path = safe_zip_items(items, downloads, skipped)
            except Exception:
                out_path = None
            GLib.idle_add(self._on_zip_done, out_path, len(skipped))

        threading.Thread(target=worker, daemon=True).start()

    def _on_zip_done(self, out_path: Optional[str], skipped=0) -> bool:
        self._zip_busy = False
        if self._closed:
            return GLib.SOURCE_REMOVE
        if out_path and skipped:
            self._set_status(f'部分完成 · 跳过 {skipped} 项 · {os.path.basename(out_path)}', 8000)
        elif out_path:
            self._set_status(f'已打包：{os.path.basename(out_path)}（Downloads）', 4500)
        else:
            self._set_status('未找到可打包的常规文件', 3000)
        return GLib.SOURCE_REMOVE

    def _on_lan_share_clicked(self, *_args) -> None:
        if self._lan_proc:
            self._stop_lan_share()
            self._set_status('已停止局域网快传')
            self._rebuild_list()
            return
        items = [it for it in self._drag_items(None) if it.path and os.path.isfile(it.path)]
        if len(items) != 1:
            self._set_status('快传一次发送一个文件，请只选一项')
            return
        ctl = ROOT_DIR / 'bin' / 'liquid-ctl'
        cmd = [str(ctl) if os.access(ctl, os.X_OK) else 'liquid-ctl', 'share', items[0].path, '--timeout', '120']
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            self._lan_proc = proc
            self._rebuild_list()
            threading.Thread(target=self._watch_lan_share, args=(proc,), daemon=True).start()
        except Exception:
            self._set_status('无法启动 liquid-ctl 局域网快传')

    def _watch_lan_share(self, proc: subprocess.Popen) -> None:
        try:
            line = proc.stdout.readline().strip() if proc.stdout else ''
            if line.startswith('http') and self._lan_proc is proc:
                GLib.idle_add(self._on_lan_url, proc, line)
            proc.wait()
        finally:
            GLib.idle_add(self._on_lan_finished, proc)

    def _on_lan_url(self, proc: subprocess.Popen, url: str) -> bool:
        if not self._closed and self._lan_proc is proc:
            self._lan_url = url
            self._set_status(f'快传链接：{url}', 0)
        return GLib.SOURCE_REMOVE

    def _on_lan_finished(self, proc: subprocess.Popen) -> bool:
        if not self._closed and self._lan_proc is proc:
            self._lan_proc = None
            self._lan_url = ''
            self._set_status('局域网快传已结束', 2500)
            self._rebuild_list()
        return GLib.SOURCE_REMOVE

    def _stop_lan_share(self) -> None:
        self._lan_url = ''
        if self._lan_proc:
            try:
                self._lan_proc.terminate()
            except Exception:
                pass
            self._lan_proc = None

    def cleanup(self) -> None:
        self._closed = True
        for source in (self._zone_watch, self._zone_timeout):
            if source:
                GLib.source_remove(source)
        self._zone_watch = self._zone_timeout = 0
        self._thumb_queue.clear()
        self._thumb_cache.clear()
        if self._region_idle:
            GLib.source_remove(self._region_idle)
            self._region_idle = 0
        self._dnd.shutdown()
        self._cancel_collapse_timer()
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
            self._hover_expand_id = 0
        if self._status_timer_id:
            GLib.source_remove(self._status_timer_id)
            self._status_timer_id = 0
        if self._surface_layout_sig:
            surface = self.get_surface()
            if surface:
                try:
                    surface.disconnect(self._surface_layout_sig)
                except Exception:
                    pass
            self._surface_layout_sig = 0
        self._stop_lan_share()
        self.store.cleanup()


class DropHubApp(Gtk.Application):
    def __init__(self, edge_override: Optional[str] = None, managed: bool = False, drag_channel=False):
        flags = Gio.ApplicationFlags.NON_UNIQUE if managed else Gio.ApplicationFlags.FLAGS_NONE
        super().__init__(application_id=HUB_APP_ID, flags=flags)
        self._drag_channel = managed and drag_channel
        self._edge_override = edge_override
        self._win: Optional[DropHubWindow] = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(HUB_CSS)
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def do_activate(self):
        if not self._win:
            self._win = DropHubWindow(self, self._edge_override)
            if self._drag_channel:
                self._win.watch_drag_channel()
            sig_fn = GLibUnix.signal_add if (GLibUnix and hasattr(GLibUnix, 'signal_add')) else GLib.unix_signal_add
            sig_fn(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._on_sigterm)
            sig_fn(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._on_sigterm)
        self._win.present()

    def _on_sigterm(self) -> bool:
        if self._win:
            self._win.cleanup()
        self.quit()
        return GLib.SOURCE_REMOVE


def main() -> int:
    edge = None
    managed = drag_channel = False
    args = [sys.argv[0]]
    it = iter(sys.argv[1:])
    for tok in it:
        if tok == '--edge':
            edge = next(it, None)
        elif tok == '--drag-channel':
            drag_channel = True
        elif tok == '--managed':
            managed = True
        else:
            args.append(tok)
    app = DropHubApp(edge_override=edge, managed=managed, drag_channel=drag_channel)
    return app.run(args)


if __name__ == '__main__':
    raise SystemExit(main())
