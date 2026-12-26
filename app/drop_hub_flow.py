"""Native LocalSend file-flow overlay for Drop Hub."""

from __future__ import annotations

import math
import os
import json
import dataclasses
import transfer_service as service
import threading
import time
from typing import Callable, Optional

import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gdk, GLib, Gtk, Gio, Pango, PangoCairo

from drop_hub_logic import format_size, safe_display_text, short_hub_title
from localsend_client import (
    DEFAULT_PORT,
    LocalSendClient,
    LocalSendDevice,
    TransferProgress,
    format_transfer_speed,
)

FLOW_CSS = """
.flow-card {
    background-color: alpha(@theme_bg_color, 0.97);
    color: @theme_fg_color;
    border-radius: 24px;
    border: 1px solid alpha(@theme_fg_color, 0.12);
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.34);
    padding: 14px 16px;
}
.flow-title {
    font-size: 16px;
    font-weight: 700;
}
.flow-sub {
    font-size: 12px;
    opacity: 0.78;
}
.flow-pill {
    border-radius: 99px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
}
"""


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float):
    r = max(1.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
    cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


def _device_icon(cr, dev, x, y):
    kind = (dev.device_type or '').lower()
    mobile = any(t in kind for t in ('phone', 'mobile', 'tablet', 'pad'))
    w, h = (15, 24) if mobile else (26, 17)
    cr.save()
    cr.translate(x, y if mobile else y - 2)
    cr.set_line_width(1.8)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    _rounded_rect(cr, -w / 2, -h / 2, w, h, 3.5)
    cr.stroke()
    if mobile:
        cr.move_to(-2, 8.5)
        cr.line_to(2, 8.5)
    else:
        cr.move_to(0, 9)
        cr.line_to(0, 13)
        cr.move_to(-6, 13)
        cr.line_to(6, 13)
    cr.stroke()
    cr.restore()
    return '平板' if 'tablet' in kind or 'pad' in kind else '手机' if mobile else '电脑' if kind in ('desktop', 'laptop') else '设备'


class DropHubFlowWindow(Gtk.Window):
    """Orbital drag-or-click device flow overlay powered by LocalSend v2."""

    _css_installed = False

    def __init__(
        self,
        parent: Optional[Gtk.Window],
        paths: list[str],
        on_closed: Optional[Callable[[], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ):
        super().__init__(title='跨端流转')
        if parent is not None:
            self.set_transient_for(parent)
        self.set_modal(False)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_default_size(460, 520)

        self._install_css()
        self._paths = [p for p in paths if p and os.path.exists(p)]
        # The worker expands directory trees once, off the GTK thread.
        self._total_size = sum(os.path.getsize(p) for p in self._paths if os.path.isfile(p))
        self._on_closed = on_closed
        self._on_status = on_status

        self._client = None
        self._job = None
        self._watch = None
        self._devices: list[LocalSendDevice] = []
        self._scan_stop: Optional[threading.Event] = None
        self._scanning = False
        self._transferring = False
        self._active_device_fp: str = ''
        self._last_device: Optional[LocalSendDevice] = None
        self._progress: Optional[TransferProgress] = None
        self._closed = False

        # Orbital interaction state
        self._center_xy = (214.0, 175.0)
        self._drag_active = False
        self._drag_xy = (214.0, 175.0)
        self._snap_fp: str = ''
        self._hover_fp: str = ''
        self._orb_rects: list[tuple[LocalSendDevice, float, float, float]] = []
        self._pulse_phase = 0.0
        self._last_tick = time.monotonic()
        self._tick_id = 0

        self._layouts = {}
        self._motion_settings = getattr(parent, '_settings', None)
        self._reset_id = 0
        self._island_online = False
        self._build_ui()
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._island_watch = Gio.bus_watch_name_on_connection(
            self._bus, service.BUS + '.Island', Gio.BusNameWatcherFlags.NONE,
            lambda *_: setattr(self, '_island_online', True),
            lambda *_: setattr(self, '_island_online', False))
        self._net = Gio.NetworkMonitor.get_default()
        self._net_id = self._net.connect('network-changed', self._network_changed)
        self._reset_watch = self._bus.signal_subscribe(service.BUS, service.BUS, 'NetworkReset',
            service.PATH, None, Gio.DBusSignalFlags.NONE, self._network_changed)
        self.connect('close-request', self._on_close_request)
        self._start_scan()

    @classmethod
    def _install_css(cls):
        if cls._css_installed:
            return
        display = Gdk.Display.get_default()
        if display is not None:
            prov = Gtk.CssProvider()
            prov.load_from_string(FLOW_CSS)
            Gtk.StyleContext.add_provider_for_display(display, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            cls._css_installed = True

    def _is_dark(self) -> bool:
        try:
            rgba = self.get_style_context().get_color()
            return (0.2126 * rgba.red + 0.7152 * rgba.green + 0.0722 * rgba.blue) > 0.55
        except Exception:
            return True

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.add_css_class('flow-card')
        self.set_child(root)

        # Header
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        count = len(self._paths)
        if count == 1:
            head_txt = short_hub_title(safe_display_text(os.path.basename(self._paths[0])), 22)
        elif count > 1:
            head_txt = f'已选 {count} 个文件准备流转'
        else:
            head_txt = '文件流转'
        title_lbl = Gtk.Label(label=head_txt, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=27, xalign=0)
        title_lbl.add_css_class('flow-title')
        summary = f'{count} 项' if any(os.path.isdir(p) for p in self._paths) else format_size(self._total_size, False, 'file')
        sub_lbl = Gtk.Label(
            label=f'{summary} · 点击设备发送，或将文件拖到设备上',
            xalign=0,
        )
        sub_lbl.add_css_class('flow-sub')
        title_box.append(title_lbl)
        title_box.append(sub_lbl)
        hdr.append(title_box)

        close_btn = Gtk.Button(icon_name='window-close-symbolic', css_classes=['flat', 'circular'])
        close_btn.connect('clicked', lambda *_: self.close())
        hdr.append(close_btn)
        root.append(hdr)

        # Orbital DrawingArea
        self._canvas = Gtk.DrawingArea()
        self._canvas.set_content_width(428)
        self._canvas.set_content_height(332)
        self._canvas.set_hexpand(True)
        self._canvas.set_vexpand(True)
        self._canvas.set_draw_func(self._on_draw)

        motion = Gtk.EventControllerMotion.new()
        motion.connect('motion', self._on_motion)
        motion.connect('leave', self._on_leave)
        self._canvas.add_controller(motion)

        drag = Gtk.GestureDrag.new()
        drag.connect('drag-begin', self._on_drag_begin)
        drag.connect('drag-update', self._on_drag_update)
        drag.connect('drag-end', self._on_drag_end)
        self._canvas.add_controller(drag)

        root.append(self._canvas)

        # Optional inline PIN bar (shown only when receiver returns 401 PIN required)
        self._pin_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, visible=False)
        self._pin_entry = Gtk.Entry(visibility=False, placeholder_text='对方开启了 PIN 保护，请输入 PIN 码', hexpand=True)
        self._pin_entry.connect('activate', self._on_pin_submit)
        pin_send = Gtk.Button(label='验证并流转', css_classes=['suggested-action', 'flow-pill'])
        pin_send.connect('clicked', self._on_pin_submit)
        self._pin_box.append(self._pin_entry)
        self._pin_box.append(pin_send)
        root.append(self._pin_box)

        # Optional inline IP bar (fallback when UDP multicast is blocked)
        self._ip_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, visible=False)
        self._ip_entry = Gtk.Entry(placeholder_text='设备局域网 IP（如 192.168.1.25 或 192.168.1.25:53317）', hexpand=True)
        self._ip_entry.connect('activate', self._on_probe_ip)
        ip_go = Gtk.Button(label='连接设备', css_classes=['flow-pill'])
        ip_go.connect('clicked', self._on_probe_ip)
        self._ip_box.append(self._ip_entry)
        self._ip_box.append(ip_go)
        root.append(self._ip_box)

        # Status + Progress Bar
        self._status_lbl = Gtk.Label(label='正在查找附近设备…', xalign=0, wrap=True)
        self._status_lbl.add_css_class('flow-sub')
        root.append(self._status_lbl)

        self._pbar = Gtk.ProgressBar(show_text=True, visible=False)
        root.append(self._pbar)

        # Bottom Actions
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._rescan_btn = Gtk.Button(label='重新扫描', css_classes=['flow-pill'])
        self._rescan_btn.connect('clicked', lambda *_: self._start_scan())
        actions.append(self._rescan_btn)

        self._ip_toggle = ip_toggle = Gtk.ToggleButton(label='输入 IP', css_classes=['flow-pill'])
        ip_toggle.connect('toggled', lambda b: self._ip_box.set_visible(b.get_active()))
        actions.append(ip_toggle)

        self._cancel_btn = Gtk.Button(label='取消传输', css_classes=['destructive-action', 'flow-pill'], visible=False)
        self._cancel_btn.connect('clicked', self._on_cancel_transfer)
        actions.append(self._cancel_btn)

        spacer = Gtk.Box(hexpand=True)
        actions.append(spacer)

        done_btn = Gtk.Button(label='关闭', css_classes=['flow-pill'])
        done_btn.connect('clicked', lambda *_: self.close())
        actions.append(done_btn)
        root.append(actions)

    def _start_tick(self):
        if self._tick_id or not self.get_settings().props.gtk_enable_animations:
            return
        if self._motion_settings and self._motion_settings.get_boolean('reduce-motion'):
            return
        self._last_tick = time.monotonic()
        self._tick_id = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _w, _clock):
        if self._closed or not ((self._scanning and not self._devices) or (self._transferring and self._devices)):
            self._tick_id = 0
            return False
        now = time.monotonic()
        if now - self._last_tick < 1 / 24:
            return True
        dt = min(0.08, now - self._last_tick)
        self._last_tick = now
        self._pulse_phase = (self._pulse_phase + dt * 1.4) % (2.0 * math.pi)
        if self._scanning or self._transferring or self._drag_active:
            self._canvas.queue_draw()
        return True

    def _invalidate_devices(self):
        if self._scan_stop is not None:
            self._scan_stop.set()
        self._scan_stop = None
        self._client = None
        self._scanning = self._drag_active = False
        self._devices.clear()
        self._orb_rects.clear()
        self._snap_fp = self._hover_fp = ''
        self._canvas.set_cursor_from_name(None)
        self._pin_box.set_visible(False)
        self._pin_entry.set_text('')
        if not self._transferring:
            self._last_device = self._progress = None
            self._pbar.set_visible(False)
        self._canvas.queue_draw()

    def _network_changed(self, *_):
        if self._closed:
            return
        self._invalidate_devices()
        if not self._transferring and not self._reset_id:
            self._rescan_btn.set_sensitive(False)
            self._status_lbl.set_text('网络已变化，正在重新查找…')
            self._reset_id = GLib.timeout_add(650, self._start_scan)

    def _start_scan(self):
        self._reset_id = 0
        if self._closed or self._transferring:
            return False
        self._invalidate_devices()
        stop_ev = threading.Event()
        self._scan_stop = stop_ev
        self._scanning = True
        self._start_tick()
        self._rescan_btn.set_sensitive(False)
        self._status_lbl.set_text('正在查找附近设备…')
        self._canvas.queue_draw()

        def on_dev(dev: LocalSendDevice):
            GLib.idle_add(self._add_device, dev, stop_ev)

        def worker():
            try:
                cfg = service.settings()
                if cfg['mode'] == 'off':
                    raise RuntimeError('跨端流转已关闭，请先在设置中启用')
                client = LocalSendClient(alias=cfg['alias'], cache_dir=service.BASE)
                def publish():
                    if self._scan_stop is stop_ev and not self._closed:
                        self._client = client
                    return False
                GLib.idle_add(publish)
                if cfg['mode'] == 'smart':
                    def from_service(item):
                        dev = client._parse_device(item, item.get('ip', ''))
                        if dev is not None:
                            on_dev(dev)
                    service.discover(from_service, stop_ev, 5.5)
                else:
                    client.discover(on_dev, stop_event=stop_ev, timeout_sec=5.5)
            except Exception as exc:
                GLib.idle_add(self._on_scan_finished, stop_ev, str(exc))
            else:
                GLib.idle_add(self._on_scan_finished, stop_ev)

        threading.Thread(target=worker, daemon=True).start()

    def _add_device(self, dev: LocalSendDevice, stop_ev: threading.Event):
        if self._closed or self._scan_stop is not stop_ev or stop_ev.is_set():
            return GLib.SOURCE_REMOVE
        existing = next((i for i, d in enumerate(self._devices) if d.fingerprint == dev.fingerprint), None)
        if existing is not None:
            self._devices[existing] = dev
        else:
            self._devices.append(dev)
        if not self._transferring:
            self._status_lbl.set_text(
                f'附近有 {len(self._devices)} 台设备'
            )
        self._canvas.queue_draw()
        return GLib.SOURCE_REMOVE

    def _on_scan_finished(self, stop_ev: threading.Event, error=None):
        if self._closed or self._scan_stop is not stop_ev:
            return GLib.SOURCE_REMOVE
        self._scanning = False
        self._rescan_btn.set_sensitive(True)
        if error and not self._transferring:
            self._status_lbl.set_text(error)
        elif not self._devices and not self._transferring:
            self._status_lbl.set_text(
                '未发现设备。请在同一网络打开 LocalSend，或输入 IP 连接。'
            )
        self._canvas.queue_draw()
        return GLib.SOURCE_REMOVE

    def _on_probe_ip(self, *_args):
        if self._client is None:
            return
        raw = self._ip_entry.get_text().strip()
        if not raw:
            return
        host = raw
        port = DEFAULT_PORT
        if ':' in raw:
            h, p = raw.rsplit(':', 1)
            if p.isdigit():
                host = h.strip()
                port = int(p)
        if not host or not 1 <= port <= 65535:
            self._status_lbl.set_text('请检查地址和端口')
            return
        client, token = self._client, self._scan_stop
        self._status_lbl.set_text(f'正在探测 {host}:{port}…')

        def work():
            dev = None if service.settings()['mode'] == 'off' else client.probe_device(host, port)
            GLib.idle_add(self._on_probe_done, dev, host, port, token)

        threading.Thread(target=work, daemon=True).start()

    def _on_probe_done(self, dev: Optional[LocalSendDevice], host: str, port: int, token):
        if self._closed or token is not self._scan_stop or self._transferring:
            return GLib.SOURCE_REMOVE
        if dev is None:
            self._status_lbl.set_text(f'未能连接到 {host}:{port}（请检查设备是否打开 LocalSend 与同一局域网）')
        else:
            existing = next((i for i, d in enumerate(self._devices) if d.fingerprint == dev.fingerprint), None)
            if existing is not None:
                self._devices[existing] = dev
            else:
                self._devices.append(dev)
            self._ip_toggle.set_active(False)
            self._status_lbl.set_text(f'已添加设备：{dev.alias}（{dev.ip}）· 点击或拖向它即可发送')
            self._canvas.queue_draw()
        return GLib.SOURCE_REMOVE

    def _compute_layout(self, w: float, h: float):
        cx, cy = w * 0.5, h * 0.46
        self._center_xy = (cx, cy)
        orbit_r = min(w, h) * 0.325
        self._orb_rects = []
        n = len(self._devices)
        if n > 0:
            for idx, dev in enumerate(self._devices):
                angle = -math.pi * 0.5 + (2.0 * math.pi * idx) / n
                ox = cx + orbit_r * math.cos(angle)
                oy = cy + orbit_r * math.sin(angle)
                self._orb_rects.append((dev, ox, oy, 33.0))
        return cx, cy, orbit_r

    def _hit_device(self, x: float, y: float) -> Optional[LocalSendDevice]:
        for dev, ox, oy, rad in self._orb_rects:
            if math.hypot(x - ox, y - oy) <= rad + 12.0:
                return dev
        return None

    def _on_motion(self, _ctrl, x: float, y: float):
        dev = self._hit_device(x, y)
        fp = dev.fingerprint if dev else ''
        if fp != self._hover_fp:
            self._hover_fp = fp
            self._canvas.set_cursor_from_name('pointer' if dev else None)
            self._canvas.queue_draw()

    def _on_leave(self, _ctrl):
        if self._hover_fp:
            self._hover_fp = ''
            self._canvas.set_cursor_from_name(None)
            self._canvas.queue_draw()

    def _on_drag_begin(self, gesture: Gtk.GestureDrag, start_x: float, start_y: float):
        if self._transferring:
            return
        cx, cy = self._center_xy
        if math.hypot(start_x - cx, start_y - cy) <= 46.0 and self._devices:
            self._drag_active = True
            self._drag_xy = (start_x, start_y)
            self._snap_fp = ''
            self._canvas.queue_draw()

    def _on_drag_update(self, _gesture: Gtk.GestureDrag, offset_x: float, offset_y: float):
        if not self._drag_active:
            return
        _, sx, sy = _gesture.get_start_point()
        px, py = sx + offset_x, sy + offset_y
        self._drag_xy = (px, py)
        target = self._hit_device(px, py)
        self._snap_fp = target.fingerprint if target else ''
        self._canvas.queue_draw()

    def _on_drag_end(self, gesture: Gtk.GestureDrag, offset_x: float, offset_y: float):
        _, sx, sy = gesture.get_start_point()
        ex, ey = sx + offset_x, sy + offset_y
        was_drag = self._drag_active
        self._drag_active = False
        self._snap_fp = ''
        self._canvas.queue_draw()

        if self._transferring:
            return
        if was_drag:
            target = self._hit_device(ex, ey)
            if target is not None:
                self._start_transfer(target)
                return
        # Single click on any device orb
        if math.hypot(offset_x, offset_y) < 10.0:
            clicked = self._hit_device(ex, ey)
            if clicked is not None:
                self._start_transfer(clicked)

    def _on_pin_submit(self, *_args):
        if self._last_device is None or self._transferring:
            return
        pin = self._pin_entry.get_text().strip()
        if pin:
            self._pin_box.set_visible(False)
            self._start_transfer(self._last_device, pin=pin)

    def _on_cancel_transfer(self, *_args):
        if self._job:
            self._bus.call(service.BUS, service.PATH, service.BUS, 'Respond',
                           GLib.Variant('(ss)', (self._job, 'cancel')), None,
                           Gio.DBusCallFlags.NO_AUTO_START, 2000, None, None)

    def _start_transfer(self, device: LocalSendDevice, pin: Optional[str] = None):
        if self._transferring or not self._paths or device not in self._devices:
            return
        if device.protocol != 'https':
            self._status_lbl.set_text('请在对方设备启用加密后重新搜索')
            return
        if not pin and service.trusted().get(device.alias) != device.fingerprint:
            changed = device.alias in service.trusted()
            dialog = Gtk.MessageDialog(
                transient_for=self, modal=True, text='设备证书已变化' if changed else '确认接收设备',
                secondary_text=f'{device.alias}  ·  {device.ip}\nSHA-256  {device.fingerprint[:32]}\n{device.fingerprint[32:]}')
            dialog.add_button('取消', Gtk.ResponseType.CANCEL)
            if not changed:
                dialog.add_button('仅此次', Gtk.ResponseType.OK)
                dialog.add_button('记住并发送', Gtk.ResponseType.ACCEPT)
            else:
                dialog.set_property('secondary-text', f'{device.alias} 的身份与已保存记录不符。请核实后在设置里忘记旧设备。')

            token = self._scan_stop

            def confirm(widget, response):
                widget.destroy()
                if self._closed or changed or token is not self._scan_stop or device not in self._devices:
                    return
                if response == Gtk.ResponseType.ACCEPT:
                    service.remember(device.alias, device.fingerprint)
                if response in (Gtk.ResponseType.ACCEPT, Gtk.ResponseType.OK):
                    self._dispatch(device, None)
            dialog.connect('response', confirm)
            dialog.present()
            return
        self._dispatch(device, pin)

    def _dispatch(self, device, pin):
        self._transferring = True
        self._last_device = device
        self._active_device_fp = device.fingerprint
        self._start_tick()
        self._job = None
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        if self._watch is None:
            self._watch = self._bus.signal_subscribe(service.BUS, service.BUS, 'Changed', service.PATH,
                None, Gio.DBusSignalFlags.NONE, self._changed)
        self._pin_box.set_visible(False)
        self._cancel_btn.set_visible(True)
        self._rescan_btn.set_sensitive(False)
        self._pbar.set_visible(True)
        self._pbar.set_fraction(0.0)
        self._pbar.set_text('等待对方确认…')

        def worker():
            try:
                if service.settings()['mode'] == 'off':
                    raise RuntimeError('跨端流转已关闭')
                service.ensure()
                request = json.dumps(dict(device=dataclasses.asdict(device), paths=self._paths, pin=pin))
                self._job = service.call('Send', (request,))
                # Cover an immediate PIN challenge before Send returned its id.
                for data in service.running()['cards']:
                    if data['id'] == self._job:
                        GLib.idle_add(self._job_update, data)
            except Exception as exc:
                GLib.idle_add(self._on_progress_ui, TransferProgress('error', 0, 0, 0, message=str(exc)), device)
        threading.Thread(target=worker, daemon=True).start()

    def _changed(self, _bus, _sender, _path, _interface, _name, params):
        self._job_update(json.loads(params.unpack()[0]))

    def _job_update(self, data):
        if self._closed or data.get('id') != self._job or data['phase'] == 'remove':
            return False
        fields = dict(percent=0, sent_bytes=0, total_bytes=0)
        fields.update({k: v for k, v in data.items() if k in TransferProgress.__dataclass_fields__})
        self._on_progress_ui(TransferProgress(**fields), self._last_device)
        if data['phase'] in ('done', 'error', 'cancelled', 'rejected'):
            self._job = None
        if data['phase'] == 'uploading' and self._island_online:
            self.close()
        return False

    def _on_progress_ui(self, prog: TransferProgress, device: LocalSendDevice):
        if self._closed:
            return GLib.SOURCE_REMOVE
        self._progress = prog
        pct = max(0.0, min(100.0, float(prog.percent)))
        self._pbar.set_fraction(pct / 100.0)

        if prog.phase == 'waiting_accept':
            self._pbar.set_text(f'等待 {device.alias} 确认接收…')
            self._status_lbl.set_text(prog.message)
        elif prog.phase == 'uploading':
            spd = format_transfer_speed(prog.speed_bps)
            idx_txt = f'({prog.file_index}/{prog.file_count}) ' if prog.file_count > 1 else ''
            self._pbar.set_text(f'{pct:.0f}% · {spd}' if spd else f'{pct:.0f}%')
            self._status_lbl.set_text(f'正在流转到 {device.alias} {idx_txt}{prog.current_file} · {pct:.1f}%')
        elif prog.phase in ('done', 'rejected', 'cancelled', 'error'):
            self._transferring = False
            self._cancel_btn.set_visible(False)
            self._rescan_btn.set_sensitive(True)
            if prog.phase == 'done':
                self._pbar.set_fraction(1.0)
                self._pbar.set_text('100% · 已完成')
                self._status_lbl.set_text(f'已流转至 {device.alias} · 100%')
                if self._on_status:
                    self._on_status(f'已通过 LocalSend 流转至 {device.alias}（100%）')
            else:
                self._pbar.set_text(prog.message)
                self._status_lbl.set_text(prog.message)
                if prog.pin_required and device in self._devices:
                    self._pin_box.set_visible(True)
                    self._pin_entry.grab_focus()
        self._canvas.queue_draw()
        return GLib.SOURCE_REMOVE

    def _label(self, cr, text, x, y, size, width, bold=False):
        key = (text, size, width, bold)
        layout = self._layouts.get(key)
        if layout is None:
            if len(self._layouts) >= 64:
                self._layouts.clear()
            layout = self._canvas.create_pango_layout(safe_display_text(text))
            font = Pango.FontDescription.from_string('Sans Bold' if bold else 'Sans')
            font.set_absolute_size(size * Pango.SCALE)
            layout.set_font_description(font)
            layout.set_width(width * Pango.SCALE)
            layout.set_alignment(Pango.Alignment.CENTER)
            layout.set_single_paragraph_mode(True)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            self._layouts[key] = layout
        cr.move_to(round(x - width / 2), round(y - layout.get_pixel_size()[1] / 2))
        PangoCairo.show_layout(cr, layout)

    def _on_draw(self, _area, cr: cairo.Context, w: int, h: int):
        dark = self._is_dark()
        cx, cy, orbit_r = self._compute_layout(float(w), float(h))

        # Background subtle radial glow
        bg_grad = cairo.RadialGradient(cx, cy, 8, cx, cy, max(w, h) * 0.56)
        if dark:
            bg_grad.add_color_stop_rgba(0.0, 0.22, 0.56, 0.94, 0.16)
            bg_grad.add_color_stop_rgba(1.0, 0.08, 0.10, 0.16, 0.0)
        else:
            bg_grad.add_color_stop_rgba(0.0, 0.20, 0.52, 0.92, 0.13)
            bg_grad.add_color_stop_rgba(1.0, 0.92, 0.95, 1.0, 0.0)
        cr.set_source(bg_grad)
        cr.paint()

        # Orbit rings + radar sweep while scanning
        ring_col = (0.78, 0.88, 1.0, 0.16) if dark else (0.12, 0.26, 0.48, 0.14)
        for mult in (0.62, 1.0, 1.24):
            cr.set_source_rgba(*ring_col)
            cr.set_line_width(1.1)
            cr.arc(cx, cy, orbit_r * mult, 0, 2.0 * math.pi)
            cr.stroke()

        if self._scanning and not self._devices:
            sweep_r = orbit_r * (0.38 + 0.72 * ((self._pulse_phase / (2.0 * math.pi)) % 1.0))
            alpha = 0.42 * (1.0 - ((self._pulse_phase / (2.0 * math.pi)) % 1.0))
            cr.set_source_rgba(0.32, 0.78, 0.98, alpha)
            cr.set_line_width(2.0)
            cr.arc(cx, cy, sweep_r, 0, 2.0 * math.pi)
            cr.stroke()

        # Magnetic tether / Energy beam between center orb and target device
        prog = self._progress
        phase = prog.phase if prog else ''
        pct = max(0.0, min(100.0, float(prog.percent))) if prog else 0.0

        for dev, ox, oy, rad in self._orb_rects:
            is_active = dev.fingerprint == self._active_device_fp and (self._transferring or phase == 'done')
            is_snap = self._drag_active and dev.fingerprint == self._snap_fp
            if is_active or is_snap:
                sx, sy = (self._drag_xy if self._drag_active else (cx, cy))
                beam_col = (0.24, 0.84, 0.56, 0.78) if phase == 'done' else (0.34, 0.80, 1.0, 0.72)
                cr.set_source_rgba(*beam_col)
                cr.set_line_width(2.6 if is_snap else 2.2)
                cr.move_to(sx, sy)
                cr.line_to(ox, oy)
                cr.stroke()

                if self._transferring and phase in ('waiting_accept', 'uploading'):
                    for k in range(3):
                        t = ((self._pulse_phase / (2.0 * math.pi)) + k / 3.0) % 1.0
                        dx = sx + (ox - sx) * t
                        dy = sy + (oy - sy) * t
                        cr.set_source_rgba(0.68, 0.94, 1.0, 0.95)
                        cr.arc(dx, dy, 3.6, 0, 2.0 * math.pi)
                        cr.fill()

        # Surrounding device orbs
        fg = (0.95, 0.97, 1.0, 0.96) if dark else (0.10, 0.14, 0.22, 0.96)
        sub_fg = (0.78, 0.84, 0.94, 0.76) if dark else (0.24, 0.30, 0.42, 0.78)

        for dev, ox, oy, rad in self._orb_rects:
            is_hover = dev.fingerprint == self._hover_fp
            is_snap = self._drag_active and dev.fingerprint == self._snap_fp
            is_active = dev.fingerprint == self._active_device_fp and (self._transferring or phase in ('done', 'rejected', 'error'))

            r_draw = rad * (1.10 if (is_hover or is_snap) else 1.0)
            if is_hover or is_snap or is_active:
                halo = cairo.RadialGradient(ox, oy, r_draw * 0.5, ox, oy, r_draw * 1.45)
                if phase == 'done' and is_active:
                    halo.add_color_stop_rgba(0.0, 0.24, 0.86, 0.55, 0.38)
                else:
                    halo.add_color_stop_rgba(0.0, 0.34, 0.78, 1.0, 0.36)
                halo.add_color_stop_rgba(1.0, 0.34, 0.78, 1.0, 0.0)
                cr.set_source(halo)
                cr.arc(ox, oy, r_draw * 1.45, 0, 2.0 * math.pi)
                cr.fill()

            orb_grad = cairo.LinearGradient(ox - r_draw, oy - r_draw, ox + r_draw, oy + r_draw)
            if dark:
                orb_grad.add_color_stop_rgba(0.0, 0.20, 0.28, 0.42, 0.92)
                orb_grad.add_color_stop_rgba(1.0, 0.12, 0.16, 0.26, 0.94)
            else:
                orb_grad.add_color_stop_rgba(0.0, 0.98, 0.99, 1.0, 0.96)
                orb_grad.add_color_stop_rgba(1.0, 0.88, 0.93, 0.99, 0.94)
            cr.set_source(orb_grad)
            cr.arc(ox, oy, r_draw, 0, 2.0 * math.pi)
            cr.fill_preserve()
            cr.set_source_rgba(0.45, 0.82, 1.0, 0.85 if (is_hover or is_snap) else 0.35)
            cr.set_line_width(1.6 if (is_hover or is_snap) else 1.1)
            cr.stroke()

            # Progress ring around active device orb
            if is_active:
                cr.set_line_width(3.6)
                if phase == 'done':
                    cr.set_source_rgba(0.24, 0.86, 0.56, 0.96)
                    cr.arc(ox, oy, r_draw + 4.0, 0, 2.0 * math.pi)
                    cr.stroke()
                elif phase == 'uploading':
                    cr.set_source_rgba(0.32, 0.82, 1.0, 0.96)
                    start_a = -math.pi * 0.5
                    end_a = start_a + (2.0 * math.pi * max(0.02, pct / 100.0))
                    cr.arc(ox, oy, r_draw + 4.0, start_a, end_a)
                    cr.stroke()
                elif phase == 'waiting_accept':
                    cr.set_source_rgba(0.38, 0.80, 1.0, 0.88)
                    start_a = self._pulse_phase
                    cr.arc(ox, oy, r_draw + 4.0, start_a, start_a + math.pi * 0.85)
                    cr.stroke()

            # Device badge / percentage inside orb
            cr.set_source_rgba(*fg)
            if is_active and phase in ('uploading', 'done'):
                self._label(cr, '100%' if phase == 'done' else f'{pct:.0f}%', ox, oy, 14, 62, True)
                type_label = '设备'
            else:
                type_label = _device_icon(cr, dev, ox, oy)
            self._label(cr, dev.alias, ox, oy + r_draw + 11, 12, 100, True)
            cr.set_source_rgba(*sub_fg)
            self._label(cr, dev.device_model or type_label, ox, oy + r_draw + 26, 11, 100)

        # Center File Orb (follows cursor while dragging)
        fcx, fcy = self._drag_xy if self._drag_active else (cx, cy)
        frad = 42.0
        halo_c = cairo.RadialGradient(fcx, fcy, frad * 0.4, fcx, fcy, frad * 1.55)
        halo_c.add_color_stop_rgba(0.0, 0.25, 0.68, 1.0, 0.34)
        halo_c.add_color_stop_rgba(1.0, 0.25, 0.68, 1.0, 0.0)
        cr.set_source(halo_c)
        cr.arc(fcx, fcy, frad * 1.55, 0, 2.0 * math.pi)
        cr.fill()

        cgrad = cairo.LinearGradient(fcx - frad, fcy - frad, fcx + frad, fcy + frad)
        cgrad.add_color_stop_rgba(0.0, 0.22, 0.56, 0.96, 0.94)
        cgrad.add_color_stop_rgba(1.0, 0.36, 0.34, 0.90, 0.94)
        cr.set_source(cgrad)
        cr.arc(fcx, fcy, frad, 0, 2.0 * math.pi)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.55)
        cr.set_line_width(1.6)
        cr.stroke()

        # Progress arc on center orb too
        if self._transferring or phase == 'done':
            cr.set_line_width(3.4)
            if phase == 'done':
                cr.set_source_rgba(0.32, 0.92, 0.64, 0.98)
                cr.arc(fcx, fcy, frad + 5.0, 0, 2.0 * math.pi)
                cr.stroke()
            elif phase == 'uploading':
                cr.set_source_rgba(0.62, 0.92, 1.0, 0.98)
                sa = -math.pi * 0.5
                cr.arc(fcx, fcy, frad + 5.0, sa, sa + 2.0 * math.pi * max(0.02, pct / 100.0))
                cr.stroke()

        cr.set_source_rgba(1.0, 1.0, 1.0, 0.98)
        if self._transferring and phase == 'uploading':
            main_lbl, sub_lbl = f'{pct:.0f}%', '传输中'
        elif phase == 'done':
            main_lbl, sub_lbl = '100%', '已发送'
        elif self._transferring and phase == 'waiting_accept':
            main_lbl, sub_lbl = '等待', '对方确认'
        else:
            main_lbl, sub_lbl = f'{len(self._paths)} 项', format_size(self._total_size, False, 'file')
        self._label(cr, main_lbl, fcx, fcy - 7, 16, 76, True)
        cr.set_source_rgba(0.94, 0.97, 1.0, 0.94)
        self._label(cr, sub_lbl, fcx, fcy + 12, 11, 74)

    def _on_close_request(self, *_args):
        self._closed = True
        self._net.disconnect(self._net_id)
        self._bus.signal_unsubscribe(self._reset_watch)
        Gio.bus_unwatch_name(self._island_watch)
        if self._reset_id:
            GLib.source_remove(self._reset_id)
            self._reset_id = 0
        if self._tick_id:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = 0
        if self._scan_stop is not None:
            self._scan_stop.set()
        if self._watch is not None:
            self._bus.signal_unsubscribe(self._watch)
            self._watch = None
        if self._on_closed:
            self._on_closed()
        return False
