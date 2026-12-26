#!/usr/bin/python3
"""Huawei SuperHub-style edge-docked File Transfer Station for Liquid Shell."""

from __future__ import annotations

import os
from collections import deque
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
if __name__=='__main__':
    sys.path.insert(0,str(APP_DIR.parent/'sdk'))
    from liquid_island.policy import acquire_component_lock,PolicyError
    try:
        # Keep the lease until actual process exit, not just window close.
        _runtime_fd=acquire_component_lock()
    except (OSError,PolicyError) as exc:
        print('Liquid Glass: '+str(exc),file=sys.stderr)
        raise SystemExit(1)

from drop_hub_dnd import DropHubDndController
from drop_hub_flow import DropHubFlowWindow
import transfer_service
from drop_hub_reveal import reveal_file
from drop_hub_logic import (drag_zone, duplicates, HubItem, HubStore, compute_window_geometry,
                            format_size, safe_zip_items, safe_display_text, short_hub_title)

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

IDLE_STRIP_THICK = 6
IDLE_STRIP_LEN_TOP = 52
IDLE_STRIP_LEN_SIDE = 48

HUB_CSS = """
window.hub-window {
    background-color: transparent;
    background-image: none;
    box-shadow: none;
    border: none;
}

@define-color dock_accent @theme_selected_bg_color;
@define-color dock_ink @theme_fg_color;
@define-color dock_base @theme_bg_color;

.hub-handle {
    background-color: alpha(@dock_base,0.76);
    border: 1px solid alpha(@dock_ink,0.19);
    border-radius: 10px;
    color: @dock_ink;
}
.hub-handle.edge-left { border-radius: 0 10px 10px 0; }
.hub-handle.edge-right { border-radius: 10px 0 0 10px; }
.hub-handle.edge-top { border-radius: 0 0 10px 10px; }
.hub-handle.idle-ghost { background-color: alpha(@dock_ink,0.30); border: none; }
.hub-handle.armed, .hub-handle:hover {
    background-color: alpha(@dock_base,0.94);
    border-color: alpha(@dock_ink,0.45);
}
.hub-drawer {
    background-color: alpha(mix(@dock_base,@dock_accent,0.035),0.91);
    color: @dock_ink;
    border: 1px solid alpha(@dock_ink,0.14);
    border-radius: 23px;
    box-shadow: inset 0 1px 0 alpha(white,0.14);
    padding: 5px;
}
.hub-drawer.edge-left { border-radius: 0 23px 23px 0; }
.hub-drawer.edge-right { border-radius: 23px 0 0 23px; }
.hub-drawer.edge-top { border-radius: 0 0 23px 23px; }
.hub-drawer.pinned { border-color: alpha(@dock_accent,0.65); }
.hub-drawer.dropping {
    background-color: alpha(mix(@dock_base,@dock_accent,0.22),0.91);
    border-color: @dock_accent;
}
.hub-grid, .hub-drawer scrolledwindow, .hub-drawer viewport {
    background: transparent;
    border: none;
    box-shadow: none;
}
.hub-handle, .hub-drawer, .hub-cell {
    transition: background-color 150ms ease-out, border-color 150ms ease-out;
}
.hub-cell {
    background: transparent;
    color: @dock_ink;
    border: 1px solid transparent;
    border-radius: 13px;
    margin: 2px;
}
.hub-cell:hover {
    background-color: alpha(@dock_ink,0.065);
    border-color: alpha(@dock_ink,0.13);
}
.hub-cell.selected {
    background-color: alpha(@dock_accent,0.18);
    border-color: alpha(@dock_accent,0.35);
}
.hub-tile, .hub-tile:hover, .hub-tile:checked, .hub-tile:active {
    background: transparent;
    border: none;
    box-shadow: none;
    color: @dock_ink;
    border-radius: 12px;
    min-width: 0;
    min-height: 0;
    padding: 5px;
}
.hub-tile:focus-visible { outline: 2px solid @dock_accent; outline-offset: -2px; }
.hub-drawer.entering .hub-grid { opacity: 0.55; }
.hub-drawer.revealed .hub-grid { opacity: 1; transition: opacity 145ms ease-out; }
.hub-window.instant * { transition: none; }
.hub-file-name {
    font-size: 12px;
    font-weight: 500;
    color: @dock_ink;
}
.hub-empty-icon { padding: 12px; color: @dock_accent; }
.hub-popover > contents { padding: 6px; border-radius: 16px; }
.hub-popover button { padding: 5px 10px; border-radius: 9px; }
.hub-popover button.remove { color: @error_color; }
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
        self._thumb_queue = deque()
        self._thumb_busy = False
        self._checking = False
        self._duplicates = set()
        self._expanded = False
        self._pinned = False
        self._collection = set()
        self._menu_open = False
        self._open_menus = set()
        self._item_popovers = {}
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
        self._transfer_watch = transfer_service.watch_received(self._on_received)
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

    def _apply_edge_layout(self, edge: str) -> None:
        self._edge = edge
        self._win_w, self._win_h, self._handle_rect = compute_window_geometry(edge)
        self.set_default_size(self._win_w, self._win_h)
        self.set_size_request(self._win_w, self._win_h)
        self._overlay.set_size_request(self._win_w, self._win_h)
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

            self._handle_ico.set_visible(True)
        else:
            self._handle_inner.set_orientation(Gtk.Orientation.HORIZONTAL)
            self._handle.set_halign(Gtk.Align.CENTER)
            self._handle.set_valign(Gtk.Align.START)

            self._handle_ico.set_visible(True)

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
        controls.set_size_request(270, -1)

        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_hexpand(True)
        self._scroll.set_vexpand(True)
        self._list_box = Gtk.Box()
        self._scroll.set_child(self._list_box)
        self._grid = Gtk.Box(spacing=1, css_classes=['hub-grid'])
        self._drawer.add_css_class('entering')
        wheel = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        wheel.connect('scroll', self._scroll_files)
        self._scroll.add_controller(wheel)
        self._drawer.append(self._scroll)

        # Keep every global command available, but never allocate a visible
        # toolbar. Right click blank space or use the item's context menu.
        pop, box = self._make_menu(self._drawer)
        self._actions = pop
        self._actions_pop = pop
        pop.connect('show', lambda *_: controls.set_visible(True))
        pop.connect('closed', lambda *_: controls.set_visible(False))
        box.append(controls)
        receive = Gtk.Label(xalign=0, wrap=True, max_width_chars=28, css_classes=['dim-label'])
        box.append(receive)
        transfer_service.watch_status(receive, lambda message, _: receive.set_text('跨端流转 · ' + message))
        self._status_lbl = Gtk.Label(wrap=True, max_width_chars=28, selectable=True, visible=False)
        box.append(self._status_lbl)
        self._action(pop, box, '手机接收', lambda: self._open_flow_window([], receive_only=True))
        self._action(pop, box, '添加文件', self._on_pick_files)
        self._pin_btn = self._action(pop, box, '保持展开 · 连续收集', self._on_toggle_pin)
        self._select_all_btn = self._action(pop, box, '全选当前列表', self._on_toggle_select_all)
        self._action(pop, box, '打包为 ZIP', self._on_zip_clicked)
        self._share_btn = self._action(pop, box, '局域网快传', self._on_lan_share_clicked)
        self._action(pop, box, '移除未固定项', self._on_clear_clicked, True)
        self._action(pop, box, '收起中转站', lambda *_: self.set_expanded(False))

        menu_click = Gtk.GestureClick(button=3)
        menu_click.connect('pressed', self._on_drawer_menu)
        self._drawer.add_controller(menu_click)

        drawer_motion = Gtk.EventControllerMotion()
        drawer_motion.connect('enter', self._on_drawer_enter)
        drawer_motion.connect('leave', self._on_drawer_leave)
        self._reveal = Gtk.Revealer(hexpand=True, vexpand=True)
        self._reveal.set_child(self._drawer)
        overlay.add_controller(drawer_motion)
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
            spacing=0,
        )
        inner.set_halign(Gtk.Align.CENTER)
        inner.set_valign(Gtk.Align.CENTER)
        inner.set_hexpand(True)
        inner.set_vexpand(True)
        self._handle_inner = inner

        self._handle_ico = Gtk.Image.new_from_icon_name('folder-download-symbolic')
        self._handle_ico.set_pixel_size(14)

        inner.append(self._handle_ico)
        self._handle.append(inner)

        self._label(self._handle, '中转站')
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
        if isinstance(button, Gtk.MenuButton):
            button.set_popover(pop)
        else:
            pop.set_parent(button)
        def opened(*_):
            self._open_menus.add(pop)
            self._menu_open = True
            self._cancel_collapse_timer()
        def closed(*_):
            self._open_menus.discard(pop)
            self._menu_open = bool(self._open_menus)
            if not self._menu_open and not self._closed and self._expanded and not self._pointer_in_drawer:
                self._schedule_collapse(500)
        pop.connect('show', opened)
        pop.connect('closed', closed)
        return pop, box

    @staticmethod
    def _action(pop, box, label, callback, remove=False):
        button = Gtk.Button(label=label, css_classes=['flat'])
        if remove:
            button.add_css_class('remove')
        def run(*_):
            pop.popdown()
            callback()
        button.connect('clicked', run)
        box.append(button)
        return button

    @staticmethod
    def _label(widget, text):
        widget.update_property([Gtk.AccessibleProperty.LABEL], [text])

    def _menu_position(self, pop):
        pop.set_position({'left': Gtk.PositionType.RIGHT, 'right': Gtk.PositionType.LEFT,
                          'top': Gtk.PositionType.BOTTOM}[self._edge])

    def _show_actions_menu(self, x=None, y=None):
        self._menu_position(self._actions)
        rect = Gdk.Rectangle()
        rect.x = int(x if x is not None else self._drawer.get_width() / 2)
        rect.y = int(y if y is not None else self._drawer.get_height() / 2)
        rect.width = rect.height = 1
        self._actions.set_pointing_to(rect)
        if self._drawer.get_mapped():
            self._actions.popup()

    def _on_drawer_menu(self, gesture, _n, x, y):
        # Tile right-click owns its own menu and claims the sequence first.
        if self._expanded and not self._menu_open:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self._show_actions_menu(x, y)

    def _show_search(self, enabled):
        if enabled:
            self._show_actions_menu()
            if self._drawer.get_mapped():
                self._search.grab_focus()
        else:
            self._actions.popdown()
            self._reset_filter()

    def _scroll_files(self, _controller, dx, dy):
        if self._edge != 'top' or abs(dx) >= abs(dy):
            return False
        adj = self._scroll.get_hadjustment()
        adj.set_value(adj.get_value() + dy * 46)
        return True

    def _sync_transition(self):
        top = self._edge == 'top'
        axis = Gtk.Orientation.HORIZONTAL if top else Gtk.Orientation.VERTICAL
        for widget in (self._drawer, self._grid, self._list_box):
            widget.set_orientation(axis)
        self._grid.set_halign(Gtk.Align.START if top else Gtk.Align.CENTER)
        self._grid.set_valign(Gtk.Align.CENTER if top else Gtk.Align.START)
        auto, never = Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER
        self._scroll.set_policy(auto if top else never, never if top else auto)
        self._drawer.set_size_request(self._win_w, self._win_h)
        self._reveal.set_halign(Gtk.Align.FILL if top else
                                Gtk.Align.START if self._edge == 'left' else Gtk.Align.END)
        self._reveal.set_valign(Gtk.Align.START if top else Gtk.Align.FILL)
        direction = {'left': Gtk.RevealerTransitionType.SLIDE_RIGHT,
                     'right': Gtk.RevealerTransitionType.SLIDE_LEFT,
                     'top': Gtk.RevealerTransitionType.SLIDE_DOWN}
        self._slide_direction = direction[self._edge]
        self._reveal.set_transition_type(self._slide_direction)

    def _drawer_motion(self, opening):
        # GTK handles reversals at its current progress. Keep the parent overlay
        # and its Wayland drop/input region stationary throughout.
        style, base, reduced = 'spring', 300, False
        if self._settings:
            schema = self._settings.props.settings_schema
            if schema.has_key('reduce-motion'):
                reduced = self._settings.get_boolean('reduce-motion')
            if schema.has_key('island-animation-style'):
                style = self._settings.get_string('island-animation-style')
            if schema.has_key('island-animation-duration-ms'):
                base = self._settings.get_int('island-animation-duration-ms')
        instant = reduced or style == 'none' or not self.get_settings().props.gtk_enable_animations
        if instant:
            self.add_css_class('instant')
        else:
            self.remove_css_class('instant')
        fade = style == 'fade'
        transition = Gtk.RevealerTransitionType.CROSSFADE if fade else self._slide_direction
        if not self._reveal.get_child_revealed() and not self._reveal.get_reveal_child():
            self._reveal.set_transition_type(transition)
        duration = min(320, max(140, round(base * (0.83 if opening else 0.55))))
        if self._drag_over or self._drag_out_active:
            duration = min(duration, 115)
        self._reveal.set_transition_duration(0 if instant else duration)
        self._drawer.remove_css_class('entering' if opening else 'revealed')
        if not instant and not fade and not self._drag_over:
            self._drawer.add_css_class('revealed' if opening else 'entering')
        else:
            self._drawer.remove_css_class('entering')
            self._drawer.remove_css_class('revealed')

    def _on_key(self, _controller, key, _code, state):
        if not self._expanded:
            return False
        if key == Gdk.KEY_Escape:
            if self._menu_open:
                return False
            if self._search.get_text() or self._kind.get_selected():
                self._show_search(False)
            else:
                self.set_expanded(False)
            return True
        if self._menu_open:
            return False
        if key in (Gdk.KEY_a, Gdk.KEY_A) and state & Gdk.ModifierType.CONTROL_MASK:
            self._on_toggle_select_all()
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
            if self._edge == 'top':
                self._handle.set_size_request(IDLE_STRIP_LEN_TOP, IDLE_STRIP_THICK)
            else:
                self._handle.set_size_request(IDLE_STRIP_THICK, IDLE_STRIP_LEN_SIDE)
        else:
            self._handle.remove_css_class('idle-ghost')
            self._handle_inner.set_visible(True)
            self._handle_ico.set_visible(True)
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
            self._set_status('')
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

    def _on_received(self, paths):
        if not self._closed and self.store.add_paths(paths):
            self._rebuild_list()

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
            self._pin_btn.set_label('结束连续收集')
            self._drawer.add_css_class('pinned')
            self._set_status('连续收集已开启 · 可从不同窗口依次拖入')
            self._cancel_collapse_timer()
        else:
            self._pin_btn.set_label('保持展开 · 连续收集')
            self._drawer.remove_css_class('pinned')
            self._set_status('')
        self._sync_handle_visibility_mode()

    def _reset_filter(self):
        self._kind.set_selected(0)
        self._search.set_text('')

    def _visible_ids(self):
        return {i.id for i, row in getattr(self, '_rows', []) if row.get_visible()}

    def _drag_items(self, anchor_id):
        return self.store.get_drag_items(anchor_id, self._visible_ids())

    def _sync_selection(self):
        visible = self._visible_ids()
        n = len(visible)
        selected = sum(i.selected for i in self.store.items if i.id in visible)
        self._select_all_btn.set_label('取消全选' if n and n == selected else '全选当前列表')
        self._select_all_btn.set_sensitive(n > 0)
        if n and n == selected:
            self._select_all_btn.add_css_class('active')
        else:
            self._select_all_btn.remove_css_class('active')

    def _on_toggle_select_all(self, *_args) -> None:
        visible = self._visible_ids()
        if not visible:
            return
        value = not all(i.selected for i in self.store.items if i.id in visible)
        for item, row in self._rows:
            if item.id in visible:
                item.selected = value
                row.get_child().set_active(value)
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
        self._drawer_motion(expanded)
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
            # The input surface stays put while the child slides into view.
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
        if not text and not self._lan_url:
            self._status_lbl.set_visible(False)
            return
        self._status_lbl.set_text(self._lan_url or text)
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
            matches = bool(self._visible_ids())
            self._grid.set_visible(matches)
            self._no_match.set_visible(not matches)
        self._sync_selection()

    def _rebuild_list(self) -> None:
        self._collection.intersection_update(i.id for i in self.store.items)
        self._rows = []
        self._thumb_epoch += 1
        self._thumb_queue.clear()
        self._clear_item_popovers()
        while (child := self._grid.get_first_child()) is not None:
            self._grid.remove(child)
        while (child := self._list_box.get_first_child()) is not None:
            self._list_box.remove(child)

        items = self.store.items
        count = len(items)
        if count > 0:
            self._handle.add_css_class('has-items')
        else:
            self._handle.remove_css_class('has-items')

        if not count:
            self._sync_selection()
        self._share_btn.set_visible(self._lan_share_enabled)
        self._share_btn.set_label('停止快传' if self._lan_proc else '局域网快传')
        self._sync_handle_visibility_mode()
        if not self._expanded:
            self._queue_input_region()

        if count == 0:
            self._list_box.append(self._blank_icon('folder-download-symbolic'))
            return

        self._list_box.append(self._grid)
        for item in items:
            row = self._make_item_tile(item)
            self._rows.append((item,row))
            self._grid.append(row)
        self._no_match = self._blank_icon('system-search-symbolic')
        self._list_box.append(self._no_match)
        self._filter_rows()

    @staticmethod
    def _blank_icon(name):
        icon = Gtk.Image.new_from_icon_name(name)
        icon.set_pixel_size(32)
        icon.set_hexpand(True)
        icon.set_vexpand(True)
        icon.set_halign(Gtk.Align.CENTER)
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class('hub-empty-icon')
        return icon

    def _clear_item_popovers(self):
        for pop in self._item_popovers.values():
            pop.popdown()
            self._open_menus.discard(pop)
            if pop.get_parent() is not None:
                pop.unparent()
        self._item_popovers.clear()
        self._menu_open = bool(self._open_menus)

    def _make_item_tile(self, item: HubItem) -> Gtk.Widget:
        tile = Gtk.Overlay(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        tile.add_css_class('hub-cell')
        button = Gtk.ToggleButton(active=item.selected)
        button.add_css_class('hub-tile')
        button.set_size_request(80, 78)
        title = safe_display_text(item.title)
        self._label(button, title)
        # Native GTK tooltip: plain text, no extra timers or file I/O.
        button.set_tooltip_text(title)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.set_halign(Gtk.Align.CENTER)
        content.set_valign(Gtk.Align.CENTER)
        icon = self._make_item_thumb(item)
        icon.set_tooltip_text(title)
        content.append(icon)
        name = Gtk.Label(label=short_hub_title(title), single_line_mode=True,
                         ellipsize=Pango.EllipsizeMode.END,
                         width_chars=6, max_width_chars=8, xalign=0.5)
        name.add_css_class('hub-file-name')
        name.set_tooltip_text(title)
        content.append(name)
        button.set_child(content)
        tile.set_child(button)

        def paint():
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

        def context(gesture, _n, _x, _y):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            pop = self._item_popovers.get(item.id)
            if pop is None:
                pop = self._item_menu(button, item)
                self._item_popovers[item.id] = pop
            self._menu_position(pop)
            pop.popup()
        right = Gtk.GestureClick(button=3)
        right.connect('pressed', context)
        button.add_controller(right)
        source = self._dnd.attach_drag_source(button, anchor_id=item.id)
        source.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        return tile

    def _item_menu(self, more, item):
        pop, box = self._make_menu(more)
        box.append(Gtk.Label(label=item.title, max_width_chars=26, ellipsize=Pango.EllipsizeMode.MIDDLE))
        box.append(Gtk.Label(label=format_size(item.size_bytes, item.is_dir, item.kind), css_classes=['dim-label']))
        box.append(Gtk.Separator())
        if item.kind in ('image', 'text') or item.path.lower().endswith(('.txt', '.md', '.log')):
            self._action(pop, box, '预览', lambda: self._preview_item(item))
        if item.path:
            # Cached popovers outlive a selection. Never reuse an old send list.
            flow = self._action(pop, box, '流转到设备…',
                                lambda: self._open_flow_window(self._resolve_flow_items(item)))
            def refresh_flow(*_):
                count = len(self._resolve_flow_items(item))
                flow.set_label(f'流转已选 {count} 项到设备…' if count > 1 else '流转到设备…')
                flow.set_sensitive(count > 0)
            refresh_flow()
            pop.connect('show', refresh_flow)
            self._action(pop, box, '打开', lambda: self._open_path(item.path))
            self._action(pop, box, '打开所在文件夹', lambda: self._reveal_path(item.path))
            self._action(pop, box, '复制路径', lambda: self._copy_path(item.path))
        self._action(pop, box, '取消固定' if item.pinned else '固定', lambda: self._toggle_item_pin(item.id))
        self._action(pop, box, '移出中转站', lambda: self._on_remove_item(item.id), True)
        if hasattr(self, '_show_actions_menu'):
            box.append(Gtk.Separator())
            self._action(pop, box, '中转站操作…', self._show_actions_menu)
        return pop

    def _make_item_thumb(self, item: HubItem) -> Gtk.Widget:
        if item.is_dir:
            img = Gtk.Image.new_from_icon_name('folder')
        elif item.kind == 'text':
            img = Gtk.Image.new_from_icon_name('accessories-text-editor')
        else:
            mime, _ = Gio.content_type_guess(item.title, None)
            img = Gtk.Image.new_from_gicon(Gio.content_type_get_icon(mime))
        img.set_pixel_size(42)
        img.set_size_request(42, 42)
        img.set_halign(Gtk.Align.CENTER)
        if item.kind == 'image' and item.path:
            self._thumb_queue.append((self._thumb_epoch, item.path, img))
            self._next_thumb()
        return img

    def _next_thumb(self):
        if self._closed or self._thumb_busy or not self._thumb_queue:
            return
        epoch, path, img = self._thumb_queue.popleft()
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

    def _resolve_flow_items(self, anchor_item: HubItem) -> list[HubItem]:
        if anchor_item.selected:
            selected = [i for i in self._drag_items(anchor_item.id) if i.path and os.path.exists(i.path)]
            if selected:
                return selected
        if anchor_item.path and os.path.exists(anchor_item.path):
            return [anchor_item]
        return []

    def _open_flow_window(self, items: list[HubItem], *, receive_only=False) -> None:
        paths = [i.path for i in items if i.path and os.path.exists(i.path)]
        if not paths and not receive_only:
            self._set_status('所选条目暂无可流转的本地文件')
            return
        if not receive_only and transfer_service.settings()['mode'] == 'off':
            self._set_status('请在中转站设置里启用跨端流转')
            return
        self._dialog_open = True
        self._cancel_collapse_timer()

        def on_closed():
            self._dialog_open = False
            if not self._closed and not self._pointer_in_drawer and self._expanded:
                self._schedule_collapse(PICK_FILES_COLLAPSE_MS)

        win = DropHubFlowWindow(
            parent=self,
            paths=paths,
            on_closed=on_closed,
            on_status=lambda msg: None if self._closed else self._set_status(msg, 4500),
        )
        win.present()
        if receive_only:
            win._enable_receive()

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
            self._set_status(url, 0)
            if self._expanded:
                self._show_actions_menu()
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
        if self._closed:
            return
        self._closed = True
        if self._transfer_watch:
            self._transfer_watch()
        self._clear_item_popovers()
        self._actions.popdown()
        self._open_menus.clear()
        self._menu_open = False
        if self._actions.get_parent() is not None:
            self._actions.unparent()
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
