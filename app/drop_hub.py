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
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango

try:
    gi.require_version('GLibUnix', '2.0')
    from gi.repository import GLibUnix
except Exception:
    GLibUnix = None

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from drop_hub_logic import (
    HubItem,
    HubStore,
    compute_window_geometry,
    format_size,
    parse_uri_list,
    safe_zip_items,
)

SCHEMA_ID = 'org.gnome.shell.extensions.liquid-glass-studio'
SCHEMA_DIR = ROOT_DIR / 'extension' / 'schemas'
HUB_APP_ID = 'io.github.lbg2002.LiquidShell.DropHub'

HUB_CSS = """
window.hub-window {
    background-color: transparent;
    background-image: none;
    box-shadow: none;
    border: none;
}

.hub-handle {
    background: linear-gradient(180deg, rgba(36, 44, 62, 0.86), rgba(22, 27, 40, 0.90));
    border: 1px solid rgba(255, 255, 255, 0.30);
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.36), inset 0 1px 0 rgba(255, 255, 255, 0.24);
}
.hub-handle.edge-right {
    border-radius: 13px 0 0 13px;
    border-right: none;
}
.hub-handle.edge-left {
    border-radius: 0 13px 13px 0;
    border-left: none;
}
.hub-handle.edge-top {
    border-radius: 0 0 13px 13px;
    border-top: none;
}
.hub-handle.has-items {
    border-color: rgba(126, 224, 255, 0.72);
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.38), inset 0 1px 0 rgba(160, 236, 255, 0.38);
}

.hub-handle-grip {
    background-color: rgba(255, 255, 255, 0.74);
    border-radius: 99px;
}
.hub-handle.has-items .hub-handle-grip {
    background-color: rgba(126, 224, 255, 0.96);
}
.hub-handle-count {
    font-size: 10px;
    font-weight: 800;
    color: #0E131D;
    background-color: #7BE0FF;
    border-radius: 99px;
    padding: 0 5px;
    min-width: 14px;
}

.hub-drawer {
    background: linear-gradient(158deg, rgba(30, 36, 52, 0.91), rgba(20, 25, 37, 0.94));
    border: 1px solid rgba(255, 255, 255, 0.24);
    border-radius: 22px;
    box-shadow: 0 16px 38px rgba(0, 0, 0, 0.46), inset 0 1px 0 rgba(255, 255, 255, 0.26);
    padding: 14px;
    color: #F6F9FF;
}
.hub-drawer.dropping {
    border: 2px solid #7BE0FF;
    background: linear-gradient(158deg, rgba(36, 54, 78, 0.94), rgba(22, 32, 48, 0.96));
}

.hub-title {
    font-size: 15px;
    font-weight: 700;
    color: #F7FAFF;
}
.hub-badge {
    background-color: rgba(123, 224, 255, 0.20);
    border: 1px solid rgba(123, 224, 255, 0.34);
    color: #8FE6FF;
    border-radius: 99px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 700;
}
.hub-status {
    font-size: 12px;
    color: rgba(226, 236, 250, 0.86);
    padding: 2px 4px;
}

.hub-icon-btn {
    background: rgba(255, 255, 255, 0.10);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 10px;
    padding: 4px 8px;
    color: #EFF4FC;
    min-height: 26px;
    min-width: 26px;
}
.hub-icon-btn:hover {
    background: rgba(255, 255, 255, 0.18);
}
.hub-icon-btn.pinned {
    background: rgba(123, 224, 255, 0.28);
    border-color: rgba(123, 224, 255, 0.62);
    color: #9EEAFF;
}

.hub-empty-box {
    border: 1px dashed rgba(255, 255, 255, 0.28);
    border-radius: 16px;
    padding: 24px 16px;
    background: rgba(255, 255, 255, 0.05);
}
.hub-empty-title {
    font-size: 14px;
    font-weight: 600;
    color: rgba(246, 250, 255, 0.94);
}
.hub-empty-sub {
    font-size: 12px;
    color: rgba(218, 228, 244, 0.72);
}

.hub-row {
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.13);
    border-radius: 13px;
    padding: 7px 10px;
}
.hub-row:hover {
    background: rgba(255, 255, 255, 0.14);
    border-color: rgba(123, 224, 255, 0.45);
}
.hub-row.selected {
    background: rgba(123, 224, 255, 0.18);
    border-color: rgba(123, 224, 255, 0.62);
}
.hub-row-title {
    font-size: 13.5px;
    font-weight: 600;
    color: #F7FAFF;
}
.hub-row-sub {
    font-size: 11.5px;
    color: rgba(220, 230, 246, 0.74);
}
.hub-drag-grip {
    opacity: 0.55;
    color: rgba(235, 242, 255, 0.82);
}
.hub-thumb {
    border-radius: 8px;
}

.hub-pill-btn {
    background: rgba(255, 255, 255, 0.10);
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 99px;
    padding: 5px 12px;
    font-size: 12.5px;
    font-weight: 600;
    color: #F2F6FE;
    min-height: 28px;
}
.hub-pill-btn:hover {
    background: rgba(255, 255, 255, 0.19);
}
.hub-drag-pill {
    background: linear-gradient(135deg, rgba(123, 224, 255, 0.28), rgba(80, 165, 255, 0.24));
    border: 1px solid rgba(123, 224, 255, 0.56);
    border-radius: 99px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 700;
    color: #E6F9FF;
}
.hub-drag-pill:hover {
    background: linear-gradient(135deg, rgba(123, 224, 255, 0.40), rgba(80, 165, 255, 0.36));
}
"""


def _load_settings() -> Optional[Gio.Settings]:
    required = ('drop-hub-edge', 'drop-hub-auto-remove', 'island-enable-lan-share')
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


def _choose_drop_action(target: Gtk.DropTarget) -> Gdk.DragAction:
    try:
        drop = target.get_current_drop()
        actions = drop.get_actions() if drop else Gdk.DragAction.COPY
        if actions & Gdk.DragAction.COPY:
            return Gdk.DragAction.COPY
        if actions & Gdk.DragAction.LINK:
            return Gdk.DragAction.LINK
    except Exception:
        pass
    return Gdk.DragAction.COPY


class DropHubWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, edge_override: Optional[str] = None):
        super().__init__(application=app, title='Liquid Drop Hub')
        self._settings = _load_settings()
        self._edge = self._resolve_edge(edge_override)
        self._auto_remove = bool(self._settings.get_boolean('drop-hub-auto-remove')) if self._settings else False
        self._lan_share_enabled = bool(self._settings.get_boolean('island-enable-lan-share')) if self._settings else False

        runtime_dir = Path(GLib.get_user_runtime_dir() or f'/tmp/liquid-hub-{os.getuid()}')
        self.store = HubStore(runtime_dir / 'liquid-drop-hub')

        self._win_w, self._win_h, self._handle_rect = compute_window_geometry(self._edge)
        self._closed = False
        self._expanded = False
        self._pinned = False
        self._dialog_open = False
        self._drag_over = False
        self._drag_out_active = False
        self._drag_out_ids: list[str] = []
        self._drag_out_thumb_path: str = ''
        self._drag_out_cancelled = False
        self._hover_expand_id = 0
        self._collapse_timer_id = 0
        self._status_timer_id = 0
        self._surface_layout_sig = 0
        self._lan_proc: Optional[subprocess.Popen] = None
        self._lan_url = ''

        self.set_decorated(False)
        self.set_resizable(False)
        self.set_default_size(self._win_w, self._win_h)
        self.set_size_request(self._win_w, self._win_h)
        self.add_css_class('hub-window')

        self._build_ui()
        self._bind_settings()
        self.connect('realize', self._on_realized)
        self.connect('map', lambda *_a: GLib.idle_add(self._update_input_region))
        self.connect('notify::default-width', lambda *_a: GLib.idle_add(self._update_input_region))
        self.connect('close-request', lambda *_a: (self.cleanup(), False)[1])

    def _on_realized(self, *_args) -> None:
        surface = self.get_surface()
        if surface and not self._surface_layout_sig:
            try:
                self._surface_layout_sig = surface.connect('layout', lambda *_a: self._update_input_region())
            except Exception:
                self._surface_layout_sig = 0
        self._update_input_region()
        GLib.idle_add(self._update_input_region)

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
        self._settings.connect('changed::drop-hub-edge', self._on_settings_changed)
        self._settings.connect('changed::drop-hub-auto-remove', self._on_settings_changed)
        self._settings.connect('changed::island-enable-lan-share', self._on_settings_changed)

    def _on_settings_changed(self, _settings, key: str) -> None:
        if self._closed:
            return
        if key == 'drop-hub-edge':
            next_edge = self._resolve_edge(None)
            if next_edge != self._edge:
                self._apply_edge_layout(next_edge)
        elif key == 'drop-hub-auto-remove':
            self._auto_remove = self._settings.get_boolean('drop-hub-auto-remove')
        elif key == 'island-enable-lan-share':
            self._lan_share_enabled = self._settings.get_boolean('island-enable-lan-share')
            if not self._lan_share_enabled:
                self._stop_lan_share()
            self._rebuild_list()

    def _apply_edge_layout(self, edge: str) -> None:
        self._edge = edge
        self._win_w, self._win_h, self._handle_rect = compute_window_geometry(edge)
        self.set_default_size(self._win_w, self._win_h)
        self.set_size_request(self._win_w, self._win_h)
        self._overlay.set_size_request(self._win_w, self._win_h)

        for cls in ('edge-right', 'edge-left', 'edge-top'):
            self._handle.remove_css_class(cls)
        self._handle.add_css_class(f'edge-{edge}')
        _, _, (_, _, hw, hh) = compute_window_geometry(edge)
        self._handle.set_size_request(hw, hh)
        if edge in ('left', 'right'):
            self._handle_inner.set_orientation(Gtk.Orientation.VERTICAL)
            self._handle.set_halign(Gtk.Align.END if edge == 'right' else Gtk.Align.START)
            self._handle.set_valign(Gtk.Align.CENTER)
            self._handle_grip.set_size_request(4, 42)
        else:
            self._handle_inner.set_orientation(Gtk.Orientation.HORIZONTAL)
            self._handle.set_halign(Gtk.Align.CENTER)
            self._handle.set_valign(Gtk.Align.START)
            self._handle_grip.set_size_request(42, 4)

        self._collapse_btn.set_icon_name(
            'go-next-symbolic' if edge == 'right' else ('go-previous-symbolic' if edge == 'left' else 'go-up-symbolic')
        )
        self._update_input_region()
        GLib.idle_add(self._update_input_region)

    def _build_ui(self) -> None:
        overlay = Gtk.Overlay()
        overlay.set_size_request(self._win_w, self._win_h)
        self._overlay = overlay
        self._attach_drop_target(overlay)
        self.set_child(overlay)

        # 1) Expanded drawer container
        self._drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._drawer.add_css_class('hub-drawer')
        self._drawer.set_visible(False)
        self._drawer.set_hexpand(True)
        self._drawer.set_vexpand(True)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        title = Gtk.Label(label='文件中转站', xalign=0)
        title.add_css_class('hub-title')
        title.set_hexpand(True)
        self._count_badge = Gtk.Label(label='0')
        self._count_badge.add_css_class('hub-badge')

        self._pin_btn = Gtk.Button(icon_name='view-pin-symbolic')
        self._pin_btn.set_tooltip_text('固定展开（不自动收起）')
        self._pin_btn.add_css_class('hub-icon-btn')
        self._pin_btn.connect('clicked', self._on_toggle_pin)

        collapse_btn = Gtk.Button(icon_name='go-next-symbolic' if self._edge == 'right' else (
            'go-previous-symbolic' if self._edge == 'left' else 'go-up-symbolic'
        ))
        collapse_btn.set_tooltip_text('收起到屏幕边缘')
        collapse_btn.add_css_class('hub-icon-btn')
        collapse_btn.connect('clicked', lambda *_a: self.set_expanded(False))
        self._collapse_btn = collapse_btn

        header.append(title)
        header.append(self._count_badge)
        header.append(self._pin_btn)
        header.append(collapse_btn)
        self._drawer.append(header)

        self._status_lbl = Gtk.Label(label='', xalign=0)
        self._status_lbl.add_css_class('hub-status')
        self._status_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._status_lbl.set_visible(False)
        self._drawer.append(self._status_lbl)

        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_vexpand(True)
        self._list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._scroll.set_child(self._list_box)
        self._drawer.append(self._scroll)

        # Drag-out batch pill + footer buttons
        self._batch_drag_lbl = Gtk.Label(label='拖出全部 (0)')
        self._batch_drag_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._batch_drag_pill.add_css_class('hub-drag-pill')
        self._batch_drag_pill.set_halign(Gtk.Align.CENTER)
        drag_icon = Gtk.Image.new_from_icon_name('edit-copy-symbolic')
        drag_icon.set_pixel_size(14)
        self._batch_drag_pill.append(drag_icon)
        self._batch_drag_pill.append(self._batch_drag_lbl)
        self._batch_drag_pill.set_tooltip_text('按住拖向任意应用（文件管理器 / 聊天软件 / 浏览器）')
        self._attach_drag_source(self._batch_drag_pill, anchor_id=None)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        add_btn = Gtk.Button(label='+ 添加')
        add_btn.add_css_class('hub-pill-btn')
        add_btn.connect('clicked', self._on_pick_files)

        zip_btn = Gtk.Button(label='打包')
        zip_btn.add_css_class('hub-pill-btn')
        zip_btn.connect('clicked', self._on_zip_clicked)

        self._share_btn = Gtk.Button(label='快传')
        self._share_btn.add_css_class('hub-pill-btn')
        self._share_btn.connect('clicked', self._on_lan_share_clicked)

        clear_btn = Gtk.Button(label='清空')
        clear_btn.add_css_class('hub-pill-btn')
        clear_btn.connect('clicked', self._on_clear_clicked)

        footer.append(add_btn)
        footer.append(zip_btn)
        footer.append(self._share_btn)
        footer.append(Gtk.Box(hexpand=True))
        footer.append(clear_btn)

        self._drawer.append(self._batch_drag_pill)
        self._drawer.append(footer)

        drawer_motion = Gtk.EventControllerMotion()
        drawer_motion.connect('enter', self._on_drawer_enter)
        drawer_motion.connect('leave', self._on_drawer_leave)
        self._drawer.add_controller(drawer_motion)

        overlay.set_child(self._drawer)

        # 2) Edge pill handle overlay (only hit-testable part when collapsed)
        _, _, (_, _, hw, hh) = compute_window_geometry(self._edge)
        self._handle = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
        )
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

        grip = Gtk.Box()
        grip.add_css_class('hub-handle-grip')
        grip.set_halign(Gtk.Align.CENTER)
        grip.set_valign(Gtk.Align.CENTER)
        self._handle_grip = grip
        if self._edge in ('left', 'right'):
            grip.set_size_request(4, 42)
        else:
            grip.set_size_request(42, 4)

        self._handle_count = Gtk.Label(label='')
        self._handle_count.add_css_class('hub-handle-count')
        self._handle_count.set_halign(Gtk.Align.CENTER)
        self._handle_count.set_valign(Gtk.Align.CENTER)
        self._handle_count.set_visible(False)

        inner.append(grip)
        inner.append(self._handle_count)
        self._handle.append(inner)

        handle_click = Gtk.GestureClick()
        handle_click.connect('pressed', lambda *_a: self.set_expanded(True))
        self._handle.add_controller(handle_click)

        handle_motion = Gtk.EventControllerMotion()
        handle_motion.connect('enter', self._on_handle_enter)
        handle_motion.connect('leave', self._on_handle_leave)
        self._handle.add_controller(handle_motion)

        overlay.add_overlay(self._handle)
        self._rebuild_list()

    def _attach_drop_target(self, widget: Gtk.Widget) -> None:
        dt = Gtk.DropTarget.new(
            GObject.TYPE_NONE,
            Gdk.DragAction.COPY | Gdk.DragAction.LINK,
        )
        dt.set_gtypes([Gdk.FileList, Gio.File, Gdk.Texture, GObject.TYPE_STRING])
        dt.connect('accept', self._on_drop_check_accept)
        dt.connect('enter', self._on_drop_enter)
        dt.connect('motion', self._on_drop_motion)
        dt.connect('leave', self._on_drop_leave)
        dt.connect('drop', self._on_drop_accept)
        widget.add_controller(dt)

    def _on_drop_check_accept(self, target: Gtk.DropTarget, drop: Gdk.Drop) -> bool:
        if self._drag_out_active or drop is None:
            return False
        if not (drop.get_actions() & target.get_actions()):
            return False
        fmts = target.get_formats()
        if fmts is not None:
            accepted = Gdk.ContentFormats.union_deserialize_mime_types(fmts)
            if not drop.get_formats().match(accepted):
                return False
        return True

    def _on_drop_motion(self, target: Gtk.DropTarget, _x: float, _y: float) -> Gdk.DragAction:
        return _choose_drop_action(target)

    def _attach_drag_source(self, widget: Gtk.Widget, anchor_id: Optional[str]) -> None:
        ds = Gtk.DragSource()
        ds.set_actions(Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        ds.connect('prepare', lambda _src, _x, _y: self._on_drag_prepare(anchor_id))
        ds.connect('drag-begin', self._on_drag_begin)
        ds.connect('drag-cancel', self._on_drag_cancel)
        ds.connect('drag-end', self._on_drag_end)
        widget.add_controller(ds)

    def _on_drop_enter(self, target: Gtk.DropTarget, *_args) -> Gdk.DragAction:
        self._drag_over = True
        self._cancel_collapse_timer()
        self.set_expanded(True)
        self._drawer.add_css_class('dropping')
        self._set_status('松开即可存入中转站')
        return _choose_drop_action(target)

    def _on_drop_leave(self, *_args) -> None:
        self._drag_over = False
        self._drawer.remove_css_class('dropping')
        self._schedule_collapse(800)

    def _on_drop_accept(self, _target, value, _x, _y) -> bool:
        self._drag_over = False
        self._drawer.remove_css_class('dropping')
        if self._drag_out_active:
            return False
        added = 0
        if isinstance(value, Gdk.FileList):
            paths = [f.get_path() or parse_uri_list(f.get_uri() or '') for f in value.get_files()]
            flat_paths = []
            for item in paths:
                if isinstance(item, list):
                    flat_paths.extend(item)
                elif item:
                    flat_paths.append(item)
            added = self.store.add_paths(flat_paths)
        elif isinstance(value, Gio.File):
            path = value.get_path()
            if path:
                added = self.store.add_paths([path])
            else:
                added = self.store.add_paths(parse_uri_list(value.get_uri() or ''))
        elif isinstance(value, (list, tuple)):
            flat_paths = []
            for entry in value:
                if isinstance(entry, Gio.File):
                    if entry.get_path():
                        flat_paths.append(entry.get_path())
                    elif entry.get_uri():
                        flat_paths.extend(parse_uri_list(entry.get_uri()))
                elif isinstance(entry, str):
                    flat_paths.extend(parse_uri_list(entry))
            added = self.store.add_paths(flat_paths)
        elif isinstance(value, Gdk.Texture):
            try:
                png_bytes = value.save_to_png_bytes().get_data()
                if self.store.add_temp_image_bytes(png_bytes):
                    added = 1
            except Exception:
                added = 0
        elif isinstance(value, str):
            uri_paths = parse_uri_list(value)
            if uri_paths:
                added = self.store.add_paths(uri_paths)
            elif self.store.add_text(value):
                added = 1
        self._rebuild_list()
        if added > 0:
            self._set_status(f'已存入 {added} 项 · 直接按住拖向其他应用', 3200)
            self._schedule_collapse(2200)
        return added > 0

    def _on_drag_prepare(self, anchor_id: Optional[str]) -> Optional[Gdk.ContentProvider]:
        items = self.store.get_drag_items(anchor_id)
        if not items:
            return None
        file_items = [it for it in items if it.kind != 'text' and it.path and os.path.exists(it.path)]
        text_items = [it for it in items if it.text]
        self._drag_out_cancelled = False
        self._drag_out_thumb_path = ''
        providers: list[Gdk.ContentProvider] = []
        drag_ids: list[str] = []
        if file_items:
            drag_ids.extend(it.id for it in file_items)
            if len(file_items) == 1 and file_items[0].kind == 'image':
                self._drag_out_thumb_path = file_items[0].path
            gfiles = [Gio.File.new_for_path(it.path) for it in file_items]
            fl = Gdk.FileList.new_from_list(gfiles)
            uris = [gf.get_uri() for gf in gfiles if gf.get_uri()]
            providers.append(Gdk.ContentProvider.new_for_value(fl))
            if uris:
                uri_payload = ('\r\n'.join(uris) + '\r\n').encode('utf-8')
                providers.append(Gdk.ContentProvider.new_for_bytes('text/uri-list', GLib.Bytes.new(uri_payload)))
                gnome_payload = ('copy\n' + '\n'.join(uris)).encode('utf-8')
                providers.append(Gdk.ContentProvider.new_for_bytes('x-special/gnome-copied-files', GLib.Bytes.new(gnome_payload)))
        joined = '\n'.join(it.text for it in text_items)
        if joined:
            drag_ids.extend(it.id for it in text_items)
            providers.append(Gdk.ContentProvider.new_for_value(joined))
        if providers:
            self._drag_out_ids = drag_ids
            return providers[0] if len(providers) == 1 else Gdk.ContentProvider.new_union(providers)
        self._drag_out_ids = []
        return None

    def _on_drag_begin(self, source: Gtk.DragSource, _drag) -> None:
        self._drag_out_active = True
        self._cancel_collapse_timer()
        if self._drag_out_thumb_path:
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(self._drag_out_thumb_path, 48, 48, True)
                source.set_icon(Gdk.Texture.new_for_pixbuf(pb), 24, 24)
                return
            except Exception:
                pass
        icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        paint = icon_theme.lookup_icon('folder-documents-symbolic', None, 32, 1, Gtk.TextDirection.NONE, 0)
        if paint:
            source.set_icon(paint, 16, 16)

    def _on_drag_cancel(self, *_args) -> bool:
        self._drag_out_cancelled = True
        return False

    def _on_drag_end(self, *_args) -> None:
        self._drag_out_active = False
        if not self._drag_out_cancelled and self._auto_remove and self._drag_out_ids:
            self.store.remove_ids(self._drag_out_ids, keep_temp_until_cleanup=True)
            self._rebuild_list()
        self._drag_out_ids = []
        self._drag_out_cancelled = False
        self._schedule_collapse(550)

    def _on_handle_enter(self, *_args) -> None:
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
        self._hover_expand_id = GLib.timeout_add(160, self._finish_hover_expand)

    def _on_handle_leave(self, *_args) -> None:
        if self._hover_expand_id:
            GLib.source_remove(self._hover_expand_id)
            self._hover_expand_id = 0

    def _finish_hover_expand(self) -> bool:
        self._hover_expand_id = 0
        self.set_expanded(True)
        return GLib.SOURCE_REMOVE

    def _on_drawer_enter(self, *_args) -> None:
        self._cancel_collapse_timer()

    def _on_drawer_leave(self, *_args) -> None:
        self._schedule_collapse(450)

    def _cancel_collapse_timer(self) -> None:
        if self._collapse_timer_id:
            GLib.source_remove(self._collapse_timer_id)
            self._collapse_timer_id = 0

    def _schedule_collapse(self, delay_ms: int) -> None:
        self._cancel_collapse_timer()
        if self._pinned or self._drag_over or self._drag_out_active or self._dialog_open:
            return
        self._collapse_timer_id = GLib.timeout_add(delay_ms, self._do_auto_collapse)

    def _do_auto_collapse(self) -> bool:
        self._collapse_timer_id = 0
        if not (self._pinned or self._drag_over or self._drag_out_active or self._dialog_open):
            self.set_expanded(False)
        return GLib.SOURCE_REMOVE

    def _on_toggle_pin(self, *_args) -> None:
        self._pinned = not self._pinned
        if self._pinned:
            self._pin_btn.add_css_class('pinned')
            self._cancel_collapse_timer()
        else:
            self._pin_btn.remove_css_class('pinned')

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        self._expanded = expanded
        if expanded:
            self._cancel_collapse_timer()
            self._drawer.set_visible(True)
            self._update_input_region()
            self._handle.set_visible(False)
        else:
            self._handle.set_visible(True)
            self._drawer.set_visible(False)
            self._update_input_region()
        GLib.idle_add(self._update_input_region)

    def _update_input_region(self) -> bool:
        if self._closed:
            return GLib.SOURCE_REMOVE
        surface = self.get_surface()
        if not surface:
            return GLib.SOURCE_REMOVE
        if self._expanded:
            sw = max(self._win_w, int(surface.get_width() or 0))
            sh = max(self._win_h, int(surface.get_height() or 0))
            rect = cairo.RectangleInt(0, 0, sw, sh)
        else:
            ok, bounds = self._handle.compute_bounds(self)
            if ok and bounds.get_width() > 1 and bounds.get_height() > 1:
                rx = max(0, int(bounds.get_x()))
                ry = max(0, int(bounds.get_y()))
                rw = min(self._win_w - rx, int(bounds.get_width() + 1.99))
                rh = min(self._win_h - ry, int(bounds.get_height() + 1.99))
                rect = cairo.RectangleInt(rx, ry, max(1, rw), max(1, rh))
            else:
                hx, hy, hw, hh = self._handle_rect
                rect = cairo.RectangleInt(hx, hy, hw, hh)
        try:
            surface.set_input_region(cairo.Region(rect))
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
        if not self._lan_url:
            self._status_lbl.set_visible(False)
        return GLib.SOURCE_REMOVE

    def _rebuild_list(self) -> None:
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

        sel_count = self.store.selected_count()
        self._batch_drag_pill.set_visible(count > 0)
        self._batch_drag_lbl.set_text(f'拖出已选 ({sel_count})' if sel_count > 0 else f'拖出全部 ({count})')
        self._share_btn.set_visible(self._lan_share_enabled)
        self._share_btn.set_label('停止快传' if self._lan_proc else '快传')
        if not self._expanded:
            GLib.idle_add(self._update_input_region)

        if count == 0:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            empty.add_css_class('hub-empty-box')
            empty.set_valign(Gtk.Align.CENTER)
            empty.set_vexpand(True)
            ico = Gtk.Image.new_from_icon_name('folder-download-symbolic')
            ico.set_pixel_size(32)
            t1 = Gtk.Label(label='把文件、图片或文字拖到这里')
            t1.add_css_class('hub-empty-title')
            t2 = Gtk.Label(label='切换应用后，可单条或批量直接拖出使用')
            t2.add_css_class('hub-empty-sub')
            empty.append(ico)
            empty.append(t1)
            empty.append(t2)
            self._list_box.append(empty)
            return

        for item in items:
            self._list_box.append(self._make_item_row(item))

    def _make_item_row(self, item: HubItem) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add_css_class('hub-row')
        if item.selected:
            row.add_css_class('selected')

        chk = Gtk.CheckButton()
        chk.set_active(item.selected)
        chk.connect('toggled', lambda btn, iid=item.id: self._on_item_toggled(iid, btn.get_active()))
        row.append(chk)

        grip_icon = Gtk.Image.new_from_icon_name('open-menu-symbolic')
        grip_icon.set_pixel_size(14)
        grip_icon.add_css_class('hub-drag-grip')
        grip_icon.set_tooltip_text('按住此条目直接拖往任意应用')
        row.append(grip_icon)

        thumb = self._make_item_thumb(item)
        row.append(thumb)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        lbl = Gtk.Label(label=item.title, xalign=0)
        lbl.add_css_class('hub-row-title')
        lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        sub = Gtk.Label(label=format_size(item.size_bytes, item.is_dir, item.kind), xalign=0)
        sub.add_css_class('hub-row-sub')
        text_col.append(lbl)
        text_col.append(sub)
        row.append(text_col)

        if item.path:
            open_btn = Gtk.Button(icon_name='document-open-symbolic')
            open_btn.add_css_class('hub-icon-btn')
            open_btn.set_tooltip_text('打开')
            open_btn.connect('clicked', lambda *_a, p=item.path: self._open_path(p))
            row.append(open_btn)

        rm_btn = Gtk.Button(icon_name='window-close-symbolic')
        rm_btn.add_css_class('hub-icon-btn')
        rm_btn.set_tooltip_text('移出中转站')
        rm_btn.connect('clicked', lambda *_a, iid=item.id: self._on_remove_item(iid))
        row.append(rm_btn)

        self._attach_drag_source(row, anchor_id=item.id)
        return row

    def _make_item_thumb(self, item: HubItem) -> Gtk.Widget:
        if item.kind == 'image' and item.path:
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(item.path, 34, 34, True)
                pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_for_pixbuf(pb))
                pic.set_size_request(34, 34)
                pic.add_css_class('hub-thumb')
                return pic
            except Exception:
                pass
        icon_name = 'text-x-generic-symbolic' if item.kind == 'text' else (
            'folder-symbolic' if item.is_dir else 'text-x-generic-symbolic'
        )
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(24)
        img.set_size_request(34, 34)
        return img

    def _on_item_toggled(self, item_id: str, active: bool) -> None:
        self.store.set_selected(item_id, active)
        self._rebuild_list()

    def _on_remove_item(self, item_id: str) -> None:
        self.store.remove_ids([item_id])
        self._rebuild_list()

    def _on_clear_clicked(self, *_args) -> None:
        self._stop_lan_share()
        self.store.clear()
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
            self._rebuild_list()
            if added:
                self._set_status(f'已加入 {added} 个文件')
        except Exception:
            pass
        self._schedule_collapse(650)

    def _open_path(self, path: str) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri_async(Gio.File.new_for_path(path).get_uri(), None, None, None)
        except Exception:
            pass

    def _on_zip_clicked(self, *_args) -> None:
        items = list(self.store.get_drag_items(None))
        if not items:
            self._set_status('中转站暂无可打包内容')
            return
        downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home())
        self._set_status('正在后台安全打包 ZIP…', 0)

        def worker():
            out_path = None
            try:
                out_path = safe_zip_items(items, downloads)
            except Exception:
                out_path = None
            GLib.idle_add(self._on_zip_done, out_path)

        threading.Thread(target=worker, daemon=True).start()

    def _on_zip_done(self, out_path: Optional[str]) -> bool:
        if self._closed:
            return GLib.SOURCE_REMOVE
        if out_path:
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
        items = [it for it in self.store.get_drag_items(None) if it.path and os.path.isfile(it.path)]
        if not items:
            self._set_status('请先添加或勾选需要快传的文件')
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
    def __init__(self, edge_override: Optional[str] = None, managed: bool = False):
        flags = Gio.ApplicationFlags.NON_UNIQUE if managed else Gio.ApplicationFlags.FLAGS_NONE
        super().__init__(application_id=HUB_APP_ID, flags=flags)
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
    managed = False
    args = [sys.argv[0]]
    it = iter(sys.argv[1:])
    for tok in it:
        if tok == '--edge':
            edge = next(it, None)
        elif tok == '--managed':
            managed = True
        else:
            args.append(tok)
    app = DropHubApp(edge_override=edge, managed=managed)
    return app.run(args)


if __name__ == '__main__':
    raise SystemExit(main())
