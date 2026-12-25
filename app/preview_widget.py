import math
import time

import cairo
import gi
gi.require_version('Gtk', '4.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gio, Gtk, Pango, PangoCairo
from functools import lru_cache

from settings_bridge import parse_rgba, resolve_effective_power_mode, resolve_shimmer_colors


@lru_cache(maxsize=64)
def _caption(text, size, bold):
    # Cairo's toy font API cannot fall back to CJK fonts on many desktops.
    context = PangoCairo.FontMap.get_default().create_context()
    layout = Pango.Layout.new(context)
    font = Pango.FontDescription.from_string('Sans')
    font.set_absolute_size(round(size * Pango.SCALE))
    font.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
    layout.set_font_description(font)
    layout.set_text(text, -1)
    return layout


def caption(cr, text, centered=False):
    layout = _caption(text, cr.get_font_matrix().yy,
                      cr.get_font_face().get_weight() == cairo.FONT_WEIGHT_BOLD)
    x, y = cr.get_current_point()
    if centered:
        w, h = layout.get_pixel_size()
        cr.move_to(x - w / 2, y - h / 2)
    else:
        cr.move_to(x, y - layout.get_baseline() / Pango.SCALE)
    PangoCairo.show_layout(cr, layout)
    cr.new_path()


def draw_symbol(cr, cx, cy, kind):
    cr.save()
    cr.translate(cx, cy)
    cr.set_line_width(1.9)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgba(1, 1, 1, 0.97)
    if kind == 0:
        for i, height in enumerate((3, 6, 9, 4, 7)):
            cr.move_to(i * 4 - 8, -height)
            cr.line_to(i * 4 - 8, height)
    elif kind == 1:
        for y in (-5, 0, 5):
            cr.move_to(-7, y)
            cr.line_to(7 if y < 5 else 2, y)
    elif kind == 2:
        rounded_rect_path(cr, -9, -7, 18, 13, 6)
        cr.move_to(-5, 6)
        cr.line_to(-6, 9)
        cr.line_to(-1, 6)
    elif kind == 3:
        cr.move_to(-5, -7)
        cr.line_to(7, 0)
        cr.line_to(-5, 7)
        cr.close_path()
        cr.fill()
    elif kind == 4:
        cr.arc(0, 0, 8, 0, math.tau)
        cr.move_to(0, -5)
        cr.line_to(0, 0)
        cr.line_to(4, 2)
    else:
        rounded_rect_path(cr, -9, -7, 18, 14, 3)
        cr.move_to(-8, -5)
        cr.line_to(0, 1)
        cr.line_to(8, -5)
    cr.stroke()
    cr.restore()


def rounded_rect_path(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float):
    if r <= 0.5:
        cr.rectangle(x, y, w, h)
        return
    r = max(1.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
    cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


class LiquidGlassPreviewWidget(Gtk.DrawingArea):
    """Interactive miniature Ubuntu/GNOME 50 desktop showing static Top Bar, touch-liquid surfaces & shimmer."""

    def __init__(self):
        super().__init__()
        self.set_content_height(345)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)

        self._backdrop_size = None
        self._config = {}
        self._power_state = {'onBattery': False, 'batteryPercent': -1, 'powerProfile': 'balanced'}
        self._preview_dark = None
        # Gio.Settings.new aborts the process if the desktop schema is missing.
        source = Gio.SettingsSchemaSource.get_default()
        schema = source.lookup('org.gnome.desktop.interface', True) if source else None
        self._iface_settings = (Gio.Settings.new_full(schema, None, None)
                                if schema and schema.has_key('color-scheme') else None)

        self._pointer_x = -1.0
        self._pointer_y = -1.0
        self._hover_target = None  # None | 'topbar' | 'dock' | 'notif' | 'popover'
        self._hovered_icon_idx = -1
        self._hovered_panel_btn_idx = -1
        self._pressed_target = None

        self._hover_anim = 0.0
        self._press_anim = 0.0
        self._sweep_pos = -0.4
        self._sweep_active = False
        self._last_tick = time.monotonic()
        self._tick_id = 0

        self._topbar_rect = (0.0, 0.0, 0.0, 0.0)
        self._panel_btn_rects = []
        self._island_pill_rect = (0.0, 0.0, 0.0, 0.0)
        self._island_card_rect = (0.0, 0.0, 0.0, 0.0)
        self._island_expanded = False
        self._dock_rect = (0.0, 0.0, 0.0, 0.0)
        self._notif_rect = (0.0, 0.0, 0.0, 0.0)
        self._icon_rects = []
        self._popover_rect = (18.0, 44.0, 153.0, 92.0)

        motion = Gtk.EventControllerMotion.new()
        motion.connect('motion', self._on_motion)
        motion.connect('leave', self._on_leave)
        self.add_controller(motion)

        click = Gtk.GestureClick.new()
        click.connect('pressed', self._on_pressed)
        click.connect('released', self._on_released)
        self.add_controller(click)

    def set_preview_dark(self, is_dark):
        self._preview_dark = None if is_dark is None else bool(is_dark)
        self.queue_draw()

    def is_preview_dark(self) -> bool:
        if self._preview_dark is not None:
            return self._preview_dark
        if self._iface_settings is not None:
            try:
                return self._iface_settings.get_string('color-scheme') == 'prefer-dark'
            except Exception:
                pass
        return False

    def update_state(self, config: dict, power_state: dict):
        power_state = {k: power_state.get(k, default) for k, default in
                       [('onBattery', False), ('batteryPercent', -1), ('powerProfile', 'balanced')]}
        if self._config == config and self._power_state == power_state:
            return
        self._config = dict(config)
        self._power_state = dict(power_state)
        if not self._config.get('island-enabled', True):
            self._island_expanded = False
        if self._config.get('shimmer-style', 'none') == 'none' or not self._config.get('shimmer-sweep-on-touch', False):
            self._sweep_active = False
        self.queue_draw()

    def _hit_test(self, x: float, y: float):
        if self._island_expanded:
            cx, cy, cw, ch = self._island_card_rect
            if cx <= x <= cx + cw and cy <= y <= cy + ch:
                return 'island-card', -1, -1
            return None, -1, -1

        ix, iy, iw, ih = self._island_pill_rect
        if self._config.get('island-enabled', True) and ix <= x <= ix + iw and iy <= y <= iy + ih:
            return 'island', -1, -1

        tx, ty, tw, th = self._topbar_rect
        if tx <= x <= tx + tw and ty <= y <= ty + th:
            pidx = -1
            for i, (bx, by, bw, bh) in enumerate(self._panel_btn_rects):
                if bx <= x <= bx + bw and by <= y <= by + bh:
                    pidx = i
                    break
            return 'topbar', -1, pidx

        dx, dy, dw, dh = self._dock_rect
        if dx <= x <= dx + dw and dy <= y <= dy + dh:
            idx = -1
            for i, (ix, iy, iw, ih) in enumerate(self._icon_rects):
                if ix <= x <= ix + iw and iy <= y <= iy + ih:
                    idx = i
                    break
            return 'dock', idx, -1

        nx, ny, nw, nh = self._notif_rect
        if nx <= x <= nx + nw and ny <= y <= ny + nh:
            return 'notif', -1, -1

        px, py, pw, ph = self._popover_rect
        if px <= x <= px + pw and py <= y <= py + ph:
            return 'popover', -1, -1

        return None, -1, -1

    def _trigger_sweep(self):
        if not self._config.get('shimmer-sweep-on-touch', False):
            self._sweep_active = False
            return
        if self._config.get('shimmer-style', 'none') == 'none':
            self._sweep_active = False
            return
        self._sweep_pos = -0.35
        self._sweep_active = True
        self._ensure_anim()

    def _ensure_anim(self):
        if self._config.get('reduce-motion') or not self.get_settings().props.gtk_enable_animations:
            if self._tick_id:
                self.remove_tick_callback(self._tick_id)
                self._tick_id = 0
            self._sweep_active = False
            self._hover_anim = float(self._hover_target is not None)
            self._press_anim = float(self._pressed_target is not None)
            self.queue_draw()
            return
        if self._tick_id:
            return
        self._last_tick = time.monotonic()
        self._tick_id = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _widget, _frame_clock):
        now = time.monotonic()
        dt = max(0.001, min(0.05, now - self._last_tick))
        self._last_tick = now

        target_hover = 1.0 if self._hover_target is not None else 0.0
        target_press = 1.0 if self._pressed_target is not None else 0.0
        dur = max(0.08, float(self._config.get('spring-duration-ms', 190)) / 1000.0)

        a_h = 1.0 - math.exp(-dt / (dur * 0.34))
        a_p = 1.0 - math.exp(-dt / 0.04)

        self._hover_anim += (target_hover - self._hover_anim) * a_h
        self._press_anim += (target_press - self._press_anim) * a_p

        if abs(target_hover - self._hover_anim) < 0.004:
            self._hover_anim = target_hover
        if abs(target_press - self._press_anim) < 0.004:
            self._press_anim = target_press

        if self._sweep_active:
            sweep_dur = max(0.14, float(self._config.get('shimmer-sweep-duration-ms', 380)) / 1000.0)
            self._sweep_pos += (dt / sweep_dur) * 1.77
            if self._sweep_pos >= 1.42:
                self._sweep_pos = 1.42
                self._sweep_active = False

        self.queue_draw()

        if not self._sweep_active and self._hover_anim == target_hover and self._press_anim == target_press:
            self._tick_id = 0
            return False
        return True

    def _on_motion(self, _ctrl, x: float, y: float):
        self._pointer_x = x
        self._pointer_y = y
        prev_target = self._hover_target
        target, icon_idx, panel_btn_idx = self._hit_test(x, y)
        if target is None and prev_target is None:
            return
        self._hover_target = target
        self._hovered_icon_idx = icon_idx
        self._hovered_panel_btn_idx = panel_btn_idx
        if target is not None and target != prev_target:
            self._trigger_sweep()
        self._ensure_anim()
        self.queue_draw()

    def _on_leave(self, _ctrl):
        self._hover_target = None
        self._hovered_icon_idx = -1
        self._hovered_panel_btn_idx = -1
        self._pressed_target = None
        self._ensure_anim()

    def _on_pressed(self, _gesture, _n_press, x: float, y: float):
        self._pointer_x = x
        self._pointer_y = y
        target, _, _ = self._hit_test(x, y)
        self._pressed_target = target
        if target == 'island':
            self._island_expanded = not self._island_expanded
        elif target != 'island-card' and self._island_expanded:
            self._island_expanded = False
        if target is not None:
            self._trigger_sweep()
        self._ensure_anim()

    def _on_released(self, _gesture, _n_press, _x: float, _y: float):
        self._pressed_target = None
        self._ensure_anim()

    def _draw_backdrop(self, cr: cairo.Context, w: int, h: int):
        pat = cairo.LinearGradient(0, 0, w, h)
        pat.add_color_stop_rgb(0.0, 0.055, 0.105, 0.26)
        pat.add_color_stop_rgb(0.45, 0.32, 0.42, 0.72)
        pat.add_color_stop_rgb(1.0, 0.11, 0.14, 0.33)
        cr.set_source(pat)
        cr.paint()

        orbs = [
            (w * 0.16, h * 0.22, w * 0.20, (0.42, 0.72, 0.98, 0.32)),
            (w * 0.18, h * 0.78, w * 0.22, (0.28, 0.74, 0.98, 0.48)),
            (w * 0.56, h * 0.30, w * 0.24, (0.58, 0.52, 0.96, 0.30)),
            (w * 0.82, h * 0.72, w * 0.20, (0.94, 0.56, 0.76, 0.44)),
        ]
        for ox, oy, rad, rgba in orbs:
            g = cairo.RadialGradient(ox, oy, 2, ox, oy, rad)
            g.add_color_stop_rgba(0.0, *rgba)
            g.add_color_stop_rgba(1.0, rgba[0], rgba[1], rgba[2], 0.0)
            cr.set_source(g)
            cr.arc(ox, oy, rad, 0, 2 * math.pi)
            cr.fill()

        # Broad translucent bands make refraction visible at small sizes.
        for i in range(3):
            cr.move_to(0, h * (0.62 + i * 0.13))
            cr.curve_to(w * 0.40, h * 1.06, w * 0.48, h * (-0.26 + i * 0.18), w, h * 0.18)
            cr.line_to(w, h)
            cr.line_to(0, h)
            cr.close_path()
            cr.set_source_rgba(0.08, 0.14, 0.45, 0.18)
            cr.fill()

    def _draw_glass_surface(
        self,
        cr: cairo.Context,
        x: float,
        y: float,
        w: float,
        h: float,
        radius: float,
        active_factor: float,
        press_factor: float,
        base_rgba: tuple,
        eff_mode: str,
        allow_shader: bool = True,
        surface: str = "",
    ):
        cfg = self._config
        curve = float(cfg.get('snell-curve', 0.52))
        reach = float(cfg.get('refraction-reach', 14))
        rim_width = float(cfg.get('fresnel-width', 2.1))
        boost = float(cfg.get('dock-glass-boost', 1.25)) if surface == 'dock' else 1.0
        refraction = float(cfg.get('refraction-strength', 0.78))
        specular = float(cfg.get('specular-strength', 0.26))
        fresnel = float(cfg.get('fresnel-gloss', 0.85))
        angle = float(cfg.get('fresnel-angle', 0))
        fringing = float(cfg.get('rgb-fringing', 0.10))
        edge_border = float(cfg.get('edge-border', 0.45))
        edge_glow = float(cfg.get('edge-glow', 0.38))
        tint_strength = float(cfg.get('tint-strength', 0.14))
        press_boost = float(cfg.get('press-refraction-boost', 0.35))
        shimmer = resolve_shimmer_colors(cfg)
        s_int = shimmer['intensity']
        s1 = shimmer['primary']
        s2 = shimmer['secondary']

        is_shader_active = allow_shader and (
            eff_mode == 'adaptive' or (eff_mode == 'touch-only' and active_factor > 0.02)
        )

        # Drop shadow
        if radius > 1.0:
            rounded_rect_path(cr, x, y + 4, w, h, radius)
            cr.set_source_rgba(0, 0, 0, 0.20 - 0.05 * press_factor)
            cr.fill()

        cr.save()
        rounded_rect_path(cr, x, y, w, h, radius)
        cr.clip()

        # Re-sample the miniature desktop through nested curved lens bands.
        # Only the backdrop is sampled, so foreground labels remain sharp.
        if (is_shader_active and refraction > 0.02
                and (surface != 'popover' or cfg.get('popup-live-backdrop', True))):
            depth = min(min(w, h) * 0.45, radius + reach)
            for band in range(12):
                inset = depth * band / 12
                inner = depth * (band + 1) / 12
                cr.save()
                rounded_rect_path(cr, x + inset, y + inset, w - 2 * inset, h - 2 * inset, max(0, radius - inset))
                rounded_rect_path(cr, x + inner, y + inner, w - 2 * inner, h - 2 * inner, max(0, radius - inner))
                cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
                cr.clip()
                profile = (1 - band / 12) ** (1 + curve * 2)
                magnify = 1 + 0.16 * refraction * boost * (0.3 + curve) * profile
                cr.translate(x + w / 2, y + h / 2)
                cr.scale(magnify, magnify)
                cr.translate(-x - w / 2, -y - h / 2)
                cr.set_source_surface(self._backdrop_surface, 0, 0)
                cr.paint()
                cr.restore()

        br, bg, bb, ba = base_rgba
        alpha = max(0.12, min(0.80, ba * 0.60 + tint_strength * 0.55))
        cr.set_source_rgba(br, bg, bb, alpha)
        cr.paint()

        # Edge refraction bands when shader active
        if is_shader_active and refraction > 0.02:
            lens_strength = refraction * boost * (1.0 + curve * 0.65) * (1.0 if eff_mode == 'adaptive' else active_factor)
            bezel = min(h * 0.48, float(cfg.get('bezel-width', 26)) * 0.5 + reach * 0.35)
            top_grad = cairo.LinearGradient(x, y, x, y + bezel)
            top_grad.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.24 * lens_strength)
            top_grad.add_color_stop_rgba(0.18 + curve * 0.18, 1.0, 1.0, 1.0, 0.32 * lens_strength)
            top_grad.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
            cr.set_source(top_grad)
            cr.rectangle(x, y, w, bezel)
            cr.fill()

            bot_grad = cairo.LinearGradient(x, y + h - bezel, x, y + h)
            bot_grad.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
            bot_grad.add_color_stop_rgba(1.0, 0.85, 0.94, 1.0, 0.28 * lens_strength)
            cr.set_source(bot_grad)
            cr.rectangle(x, y + h - bezel, w, bezel)
            cr.fill()

            glow_grad = cairo.LinearGradient(x, y, x + w, y)
            glow_grad.add_color_stop_rgba(0.0, s1[0], s1[1], s1[2], 0.16 * edge_glow * lens_strength)
            glow_grad.add_color_stop_rgba(0.5, 0.65, 0.82, 1.0, 0.12 * edge_glow * lens_strength)
            glow_grad.add_color_stop_rgba(1.0, s2[0], s2[1], s2[2], 0.16 * edge_glow * lens_strength)
            cr.set_source(glow_grad)
            cr.paint()

        # Pointer-following radial specular lens sheen
        if allow_shader and active_factor > 0.02 and cfg.get('hover-specular-follow', True) and eff_mode != 'paused':
            px = max(x, min(x + w, self._pointer_x))
            py = max(y, min(y + h, self._pointer_y))
            sheen_r = max(46.0, min(w, h) * 1.15)
            sg = cairo.RadialGradient(px, py, 2, px, py, sheen_r)
            boost = specular + press_factor * press_boost
            sg.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, min(0.58, (0.20 + boost * 0.62) * active_factor))
            sg.add_color_stop_rgba(0.5, s1[0], s1[1], s1[2], min(0.24, 0.22 * s_int * active_factor))
            sg.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
            cr.set_source(sg)
            cr.paint()

        # One-shot diagonal shimmer sweep when hovered/clicked
        if allow_shader and self._sweep_active and active_factor > 0.02 and s_int > 0.01 and eff_mode != 'paused':
            bw = max(0.08, float(cfg.get('shimmer-band-width', 0.28)))
            cx_pos = x + self._sweep_pos * w
            span = max(36.0, w * bw)
            sw_grad = cairo.LinearGradient(cx_pos - span, y, cx_pos + span, y + h * 0.45)
            sw_grad.add_color_stop_rgba(0.0, s1[0], s1[1], s1[2], 0.0)
            sw_grad.add_color_stop_rgba(0.5, s2[0], s2[1], s2[2], min(0.65, (0.25 + 0.5 * s_int) * active_factor))
            sw_grad.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
            cr.set_source(sw_grad)
            cr.paint()

        cr.restore()

        # Chromatic dispersion rim
        if is_shader_active and fringing > 0.01:
            disp = 0.25 * fringing * (1.0 if eff_mode == 'adaptive' else active_factor)
            rounded_rect_path(cr, x + 1.0, y + 1.0, w - 2.0, h - 2.0, max(0.0, radius - 1.0))
            cr.set_source_rgba(s1[0], s1[1], s1[2], disp)
            cr.set_line_width(1.6)
            cr.stroke()

        # Structural Fresnel & Shimmer rim
        if eff_mode != 'paused':
            rad = math.radians(angle)
            lx, ly = math.sin(rad), -math.cos(rad)
            gx0 = w * 0.5 - lx * w * 0.4
            gy0 = h * 0.5 - ly * h * 0.4
            gx1 = w * 0.5 + lx * w * 0.4
            gy1 = h * 0.5 + ly * h * 0.4
            rim_grad = cairo.LinearGradient(x + gx0, y + gy0, x + gx1, y + gy1)
            top_alpha = min(0.95, 0.28 + fresnel * 0.34 + specular * 0.42 + press_factor * press_boost)
            side_alpha = max(0.12, 0.16 + edge_border * 0.28)
            mix_shim = min(0.85, s_int * active_factor * 0.75)
            r0 = 1.0 * (1.0 - mix_shim) + s1[0] * mix_shim
            g0 = 1.0 * (1.0 - mix_shim) + s1[1] * mix_shim
            b0 = 1.0 * (1.0 - mix_shim) + s1[2] * mix_shim
            r1 = 1.0 * (1.0 - mix_shim) + s2[0] * mix_shim
            g1 = 1.0 * (1.0 - mix_shim) + s2[1] * mix_shim
            b1 = 1.0 * (1.0 - mix_shim) + s2[2] * mix_shim

            rim_grad.add_color_stop_rgba(0.0, r0, g0, b0, top_alpha)
            rim_grad.add_color_stop_rgba(0.5, 1.0, 1.0, 1.0, side_alpha)
            rim_grad.add_color_stop_rgba(1.0, r1, g1, b1, top_alpha * 0.74)

            rounded_rect_path(cr, x + 0.5, y + 0.5, w - 1.0, h - 1.0, radius)
            cr.set_source(rim_grad)
            cr.set_line_width((0.65 + rim_width * 0.45) * boost + 0.8 * press_factor)
            cr.stroke()

    def _draw_top_bar(self, cr: cairo.Context, w: int, eff_mode: str):
        cfg = self._config
        apply_top = bool(cfg.get('apply-top-bar', True))
        borderless = bool(cfg.get('top-bar-borderless', False))
        style = cfg.get('top-bar-style', 'static-glass')
        touch_liquid = bool(cfg.get('top-bar-touch-liquid', True))
        tb_rgba = parse_rgba(cfg.get('top-bar-tint-color', 'rgba(24,28,36,0.22)'))
        tb_op = float(cfg.get('top-bar-opacity', 0.24))
        base_rgba = (tb_rgba[0], tb_rgba[1], tb_rgba[2], tb_op)

        if apply_top and not borderless and style == 'floating-pill':
            tx, ty, tw, th, tr = 14.0, 6.0, w - 28.0, 28.0, 14.0
        else:
            tx, ty, tw, th, tr = 0.0, 0.0, float(w), 30.0, 0.0

        self._topbar_rect = (tx, ty, tw, th)
        tb_active = self._hover_anim if (self._hover_target == 'topbar' and touch_liquid) else 0.0

        if apply_top and borderless:
            pass
        elif apply_top and eff_mode != 'paused':
            self._draw_glass_surface(
                cr, tx, ty, tw, th, tr,
                0.0, 0.0,
                base_rgba,
                'eco-css' if style == 'eco-css' else eff_mode,
                allow_shader=False,
            )
        else:
            rounded_rect_path(cr, tx, ty, tw, th, tr)
            cr.set_source_rgba(0.08, 0.09, 0.11, 0.85)
            cr.fill()

        # Miniature Top Bar buttons (Activities, Clock, Dynamic Island, Quick Settings)
        island_on = bool(cfg.get('island-enabled', True))
        island_pos = cfg.get('island-position', 'center')
        clock_mode = cfg.get('island-clock-mode', 'auto')
        clock_relocated = island_on and island_pos == 'center' and clock_mode in ('auto', 'always')

        btn_specs = [('工作区', tx + 10, 62.0)]
        if island_on and tw < 710:
            # Reserve both margins for the workspace and status icons.
            pass
        elif clock_relocated:
            btn_specs.append(('11月27日 19:50', tx + tw - 210, 108.0))
        else:
            btn_specs.append(('11月27日 19:50', tx + tw * 0.5 - 56, 112.0))
        btn_specs.append(('Wi-Fi · 96%', tx + tw - 96, 86.0))

        self._panel_btn_rects = []
        shimmer = resolve_shimmer_colors(cfg)
        s1 = shimmer['primary']

        for idx, (label, bx, bw) in enumerate(btn_specs):
            by = ty + 3.0
            bh = th - 6.0
            self._panel_btn_rects.append((bx, by, bw, bh))
            is_h = (self._hover_target == 'topbar' and self._hovered_panel_btn_idx == idx and touch_liquid and apply_top)
            if is_h and tb_active > 0.02:
                rounded_rect_path(cr, bx, by, bw, bh, bh * 0.5)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.18 * tb_active)
                cr.fill_preserve()
                cr.set_source_rgba(s1[0], s1[1], s1[2], (0.45 + 0.35 * shimmer['intensity']) * tb_active)
                cr.set_line_width(1.1)
                cr.stroke()

            cr.set_source_rgba(0.96, 0.98, 1.0, 0.94)
            cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if idx == 1 else cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(11.0)
            cr.move_to(bx + bw * 0.5, by + bh * 0.5)
            caption(cr, label, True)

        # Miniature Dynamic Island Pill
        if island_on:
            max_w = max(160.0, min(480.0, float(cfg.get('island-compact-max-width', 280))))
            pw = min(198.0, max(136.0, max_w * 0.68))
            ph = th - 6.0
            py = ty + 3.0
            if island_pos == 'left':
                px = tx + 80.0
            elif island_pos == 'right':
                px = tx + tw - 104.0 - pw
            elif island_pos == 'center-left':
                px = tx + tw * 0.5 - 64.0 - pw
            elif island_pos == 'center-right':
                px = tx + tw * 0.5 + 64.0
            else:
                px = tx + (tw - pw) * 0.5

            px = max(tx + 76, min(px, tx + tw - 100 - pw))
            self._island_pill_rect = (px, py, pw, ph)
            if not self._island_expanded:
                island_hover = self._hover_anim if self._hover_target == 'island' else 0.0
                rounded_rect_path(cr, px, py, pw, ph, ph * 0.5)
                if cfg.get('island-pill-glow', True):
                    glow = cairo.LinearGradient(px, py, px + pw, py)
                    glow.add_color_stop_rgba(0.0, 0.28, 0.78, 0.94, 0.34 + 0.14 * island_hover)
                    glow.add_color_stop_rgba(0.6, 0.18, 0.32, 0.54, 0.80)
                    glow.add_color_stop_rgba(1.0, 0.42, 0.56, 0.96, 0.32 + 0.12 * island_hover)
                    cr.set_source(glow)
                    cr.fill_preserve()
                    cr.set_source_rgba(0.39, 0.84, 0.98, 0.62 + 0.22 * island_hover)
                else:
                    cr.set_source_rgba(0.08, 0.10, 0.15, 0.78 + 0.12 * island_hover)
                    cr.fill_preserve()
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.30 + 0.25 * island_hover)
                cr.set_line_width(1.0)
                cr.stroke()

                # Mini cover circle
                cr.set_source_rgba(0.28, 0.74, 0.92, 0.95)
                cr.arc(px + 12.0, py + ph * 0.5, 6.5, 0, 2 * math.pi)
                cr.fill()

                # Lyric text
                cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                cr.set_font_size(10.0)
                if cfg.get('island-follow-accent', True):
                    cr.set_source_rgba(0.42, 0.85, 0.96, 0.98)
                else:
                    cr.set_source_rgba(0.96, 0.98, 1.0, 0.95)
                cr.move_to(px + 24.0, py + ph * 0.5 + 3.5)
                caption(cr, '海岸电台 · 正在播放')

                # Accent status dot
                cr.set_source_rgba(0.39, 0.82, 1.0, 0.95)
                cr.arc(px + pw - 10.0, py + ph * 0.5, 2.8, 0, 2 * math.pi)
                cr.fill()
        else:
            self._island_pill_rect = (0.0, 0.0, 0.0, 0.0)

    def _draw_island_expanded(self, cr: cairo.Context, w: int, eff_mode: str, is_dark: bool = True, surface_rgba=None, text_rgba=None):
        cfg = self._config
        px_pill, py_pill, pw_pill, _ = self._island_pill_rect
        cw, ch = min(292.0, w - 32.0), 144.0
        pill_cx = (px_pill + pw_pill * 0.5) if pw_pill > 0 else w * 0.5
        cx = max(14.0, min(w - cw - 14.0, pill_cx - cw * 0.5))
        cy = max(4.0, py_pill + 31)
        self._island_card_rect = (cx, cy, cw, ch)

        allow_refract = bool(cfg.get('island-glass-refraction', True))
        active = 1.0 if (eff_mode != 'paused' and allow_refract) else 0.0
        card_eff = eff_mode if allow_refract else 'eco-css'
        bg = surface_rgba or ((0.09, 0.11, 0.16, 0.80) if is_dark else (0.96, 0.97, 1.0, 0.78))
        fg = text_rgba or ((0.96, 0.97, 0.99, 0.96) if is_dark else (0.08, 0.10, 0.15, 0.96))
        self._draw_glass_surface(
            cr, cx, cy, cw, ch, 24.0,
            active, 0.0,
            bg, card_eff,
            allow_shader=allow_refract, surface='island',
        )

        # Cover thumbnail
        rounded_rect_path(cr, cx + 14.0, cy + 14.0, 44.0, 44.0, 12.0)
        cr.set_source_rgba(0.28, 0.72, 0.90, 0.92)
        cr.fill()

        draw_symbol(cr, cx + 36, cy + 36, 0)

        # Metadata
        cr.set_source_rgba(fg[0], fg[1], fg[2], fg[3])
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.0)
        cr.move_to(cx + 68.0, cy + 31.0)
        caption(cr, '海岸电台')
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10.0)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.74)
        cr.move_to(cx + 68.0, cy + 48.0)
        caption(cr, '媒体播放')

        # Lyrics strip
        rounded_rect_path(cr, cx + 14.0, cy + 68.0, cw - 28.0, 26.0, 9.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.12) if is_dark else cr.set_source_rgba(0.06, 0.09, 0.15, 0.08)
        cr.fill()
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(10.5)
        if cfg.get('island-follow-accent', True):
            cr.set_source_rgba(0.32, 0.78, 0.95, 0.98) if is_dark else cr.set_source_rgba(0.07, 0.45, 0.76, 0.96)
        else:
            cr.set_source_rgba(fg[0], fg[1], fg[2], 0.95)
        cr.move_to(cx + 22.0, cy + 84.5)
        caption(cr, '海岸电台 · 正在播放')

        # Progress bar
        bar_w = cw - 28.0
        rounded_rect_path(cr, cx + 14.0, cy + 102.0, bar_w, 3.5, 1.8)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.18)
        cr.fill()
        rounded_rect_path(cr, cx + 14.0, cy + 102.0, bar_w * 0.42, 3.5, 1.8)
        cr.set_source_rgba(0.39, 0.82, 1.0, 0.96)
        cr.fill()

        # Controls circles
        mid_x = cx + cw * 0.5
        ctrl_y = cy + 124.0
        for dx, rad, is_primary in ((-36.0, 11.0, False), (0.0, 14.0, True), (36.0, 11.0, False)):
            if is_primary:
                cr.set_source_rgba(0.39, 0.82, 1.0, 0.96)
            else:
                cr.set_source_rgba(fg[0], fg[1], fg[2], 0.16)
            cr.arc(mid_x + dx, ctrl_y, rad, 0, 2 * math.pi)
            cr.fill()
            cr.save()
            cr.translate(mid_x + dx, ctrl_y)
            if is_primary:
                cr.set_source_rgb(0.03, 0.13, 0.21)
                cr.rectangle(-4, -5, 3, 10)
                cr.rectangle(1, -5, 3, 10)
            else:
                cr.set_source_rgba(*fg)
                cr.scale(1 if dx > 0 else -1, 1)
                cr.move_to(-4, -4)
                cr.line_to(2, 0)
                cr.line_to(-4, 4)
                cr.rectangle(2, -4, 2, 8)
            cr.fill()
            cr.restore()

    def _on_draw(self, _area, cr: cairo.Context, w: int, h: int):
        if self._backdrop_size != (w, h):
            self._backdrop_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            self._draw_backdrop(cairo.Context(self._backdrop_surface), w, h)
            self._backdrop_size = (w, h)
        cr.set_source_surface(self._backdrop_surface, 0, 0)
        cr.paint()

        eff = resolve_effective_power_mode(self._config, self._power_state)
        eff_mode = eff['mode']
        radius = float(self._config.get('corner-radius', 22))
        is_dark = self.is_preview_dark()
        adaptive = bool(self._config.get('adaptive-theme-tint', True))
        active_tint_key = 'dark-mode-tint-color' if (adaptive and is_dark) else 'tint-color'
        default_tint = 'rgba(22,27,39,0.78)' if is_dark else 'rgba(245,248,254,0.74)'
        tint_rgba = parse_rgba(self._config.get(active_tint_key, default_tint))
        luma = 0.2126 * tint_rgba[0] + 0.7152 * tint_rgba[1] + 0.0722 * tint_rgba[2]
        surface_dark = is_dark if adaptive else (luma < 0.52)
        text_key = 'dark-mode-text-color' if surface_dark else 'light-mode-text-color'
        default_text = 'rgba(243,246,252,0.96)' if surface_dark else 'rgba(20,26,38,0.96)'
        fg_rgba = parse_rgba(self._config.get(text_key, default_text))
        preserve_warm = bool(self._config.get('dock-preserve-tint', True))
        dock_rgba = (0.26, 0.23, 0.28, 0.65) if preserve_warm else tint_rgba

        # 0. Interactive Miniature Top Bar
        self._draw_top_bar(cr, w, eff_mode)

        # Refract the backdrop rather than unrelated text beneath expanded media.
        if self._island_expanded:
            self._notif_rect = (0, 0, 0, 0)
            self._icon_rects = []
            self._dock_rect = (0, 0, 0, 0)
            self._draw_island_expanded(cr, w, eff_mode, surface_dark, tint_rgba, fg_rgba)
            return
        self._island_card_rect = (0, 0, 0, 0)

        # 1. Floating Notification Banner (top right, below top bar)
        nw, nh = min(290.0, w * 0.44), 66.0
        nx, ny = w - nw - 18.0, 44.0
        self._notif_rect = (nx, ny, nw, nh)

        notif_active = self._hover_anim if self._hover_target == 'notif' else 0.0
        notif_press = self._press_anim if self._pressed_target == 'notif' else 0.0
        if self._config.get('apply-notifications', True):
            self._draw_glass_surface(
                cr, nx, ny, nw, nh, min(20.0, radius),
                notif_active, notif_press,
                tint_rgba, eff_mode
            )
        else:
            rounded_rect_path(cr, nx, ny, nw, nh, 16)
            cr.set_source_rgba(0.18, 0.19, 0.22, 0.90)
            cr.fill()

        rounded_rect_path(cr, nx + 12, ny + 14, 38, 38, 10)
        cr.set_source_rgba(0.24, 0.55, 0.96, 0.95)
        cr.fill()
        cr.set_source_rgba(fg_rgba[0], fg_rgba[1], fg_rgba[2], max(0.88, fg_rgba[3]))
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.2)
        draw_symbol(cr, nx + 31, ny + 33, 5)
        cr.move_to(nx + 60, ny + 29)
        caption(cr, '文件已接收')
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10.8)
        cr.set_source_rgba(fg_rgba[0], fg_rgba[1], fg_rgba[2], 0.78)
        cr.move_to(nx + 60, ny + 47)
        caption(cr, '旅行相册 · 12 张照片')

        # AppsMenu / DateMenu over the bright application window.
        px, py, pw, ph = self._popover_rect
        active = self._hover_anim if self._hover_target == 'popover' else 0.0
        pressed = self._press_anim if self._pressed_target == 'popover' else 0.0
        enabled = self._config.get('apply-panel-menus', True)
        self._draw_glass_surface(
            cr, px, py, pw, ph, min(radius, 20), max(active, pressed), pressed,
            tint_rgba, eff_mode if enabled else 'paused',
            allow_shader=enabled, surface='popover',
        )
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(11)
        cr.set_source_rgba(fg_rgba[0], fg_rgba[1], fg_rgba[2], max(0.90, fg_rgba[3]))
        cr.move_to(px + 12, py + 24)
        caption(cr, '快捷操作')
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        for idx, label in enumerate(('文件', '今日安排')):
            ry = py + 30 + idx * 28
            rounded_rect_path(cr, px + 10, ry, pw - 20, 26, 13)
            if surface_dark:
                cr.set_source_rgba(1, 1, 1, 0.14 + 0.14 * active)
            else:
                cr.set_source_rgba(1, 1, 1, 0.48 + 0.15 * active)
            cr.fill()
            cr.set_source_rgba(fg_rgba[0], fg_rgba[1], fg_rgba[2], max(0.88, fg_rgba[3]))
            cr.move_to(px + 18, ry + 17)
            caption(cr, label)

        # 2. Floating Dock Pill (bottom center)
        icon_colors = [
            (0.84, 0.72, 0.94, None),
            (0.96, 0.86, 0.42, None),
            (0.25, 0.82, 0.42, '1'),
            (0.92, 0.30, 0.28, None),
            (0.28, 0.58, 0.94, None),
            (0.18, 0.56, 0.88, '7'),
        ]
        icon_size = 34.0
        gap = 10.0
        pad_x = 14.0
        pad_y = 10.0
        dw = len(icon_colors) * icon_size + (len(icon_colors) - 1) * gap + pad_x * 2
        dh = icon_size + pad_y * 2
        dx = (w - dw) * 0.5
        dy = h - dh - 10.0
        self._dock_rect = (dx, dy, dw, dh)

        dock_active = self._hover_anim if self._hover_target == 'dock' else 0.0
        dock_press = self._press_anim if self._pressed_target == 'dock' else 0.0
        if self._config.get('apply-dock', True):
            self._draw_glass_surface(
                cr, dx, dy, dw, dh, radius,
                dock_active, dock_press,
                dock_rgba, eff_mode, surface='dock'
            )
        else:
            rounded_rect_path(cr, dx, dy, dw, dh, 18)
            cr.set_source_rgba(0.32, 0.36, 0.12, 0.88)
            cr.fill()

        self._icon_rects = []
        for idx, (ir, ig, ib, badge) in enumerate(icon_colors):
            ix = dx + pad_x + idx * (icon_size + gap)
            iy = dy + pad_y
            self._icon_rects.append((ix, iy, icon_size, icon_size))

            is_hovered_icon = self._hover_target == 'dock' and self._hovered_icon_idx == idx
            scale = 1.0
            if is_hovered_icon and self._config.get('apply-dock-icons', True):
                h_scale = float(self._config.get('hover-scale', 1.06))
                p_scale = float(self._config.get('press-scale', 0.94))
                scale = 1.0 + (h_scale - 1.0) * dock_active
                if self._pressed_target == 'dock':
                    scale *= p_scale / max(0.5, h_scale)

            cx, cy = ix + icon_size * 0.5, iy + icon_size * 0.5
            cr.save()
            cr.translate(cx, cy)
            cr.scale(scale, scale)
            cr.translate(-cx, -cy)

            if is_hovered_icon and self._config.get('apply-dock-icons', True):
                rounded_rect_path(cr, ix - 4, iy - 4, icon_size + 8, icon_size + 8, 13)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.20 * dock_active)
                cr.fill_preserve()
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.55 * dock_active)
                cr.set_line_width(1.1)
                cr.stroke()

            rounded_rect_path(cr, ix, iy, icon_size, icon_size, 11)
            cr.set_source_rgba(ir, ig, ib, 0.95)
            cr.fill()

            cr.set_source_rgba(1.0, 1.0, 1.0, 0.92)
            draw_symbol(cr, cx, cy, idx)
            cr.arc(cx, iy + icon_size + 5.0, 2.0, 0, 2 * math.pi)
            cr.fill()

            if badge:
                cr.set_source_rgba(0.93, 0.22, 0.20, 1.0)
                cr.arc(ix + icon_size - 3, iy + 4, 7.5, 0, 2 * math.pi)
                cr.fill()
                cr.set_source_rgba(1, 1, 1, 1)
                cr.set_font_size(9.5)
                cr.move_to(ix + icon_size - 6, iy + 7.5)
                caption(cr, badge)
            cr.restore()

        # 3. Miniature Hover Preview Popup when hovering a Dock icon
        if (
            self._hover_target == 'dock'
            and self._hovered_icon_idx >= 0
            and self._config.get('apply-dock-preview', True)
            and dock_active > 0.15
        ):
            ix, iy, iw, _ = self._icon_rects[self._hovered_icon_idx]
            pw, ph = 134.0, 82.0
            px = max(12.0, min(w - pw - 12.0, ix + iw * 0.5 - pw * 0.5))
            py = dy - ph - 10.0
            self._draw_glass_surface(
                cr, px, py, pw, ph, min(18.0, radius),
                dock_active, 0.0,
                tint_rgba, eff_mode
            )
            rounded_rect_path(cr, px + 10, py + 24, pw - 20, ph - 34, 8)
            cr.set_source_rgba(0.18, 0.24, 0.34, 0.65)
            cr.fill()
            cr.set_source_rgba(fg_rgba[0], fg_rgba[1], fg_rgba[2], max(0.88, fg_rgba[3]))
            cr.set_font_size(10.0)
            cr.move_to(px + 12, py + 17)
            caption(cr, '悬浮预览窗口')

        # Keep the status clear of the dock, including compact previews.
        if w >= 640:
            badge = {'paused': '已暂停', 'eco-css': '省电模式', 'adaptive': '动态折射'}.get(
                eff_mode, '触碰激活' if self._hover_target else '静态待机')
            rounded_rect_path(cr, 18, h - 48, 94, 26, 13)
            cr.set_source_rgba(0.035, 0.055, 0.12, 0.62)
            cr.fill()
            cr.set_source_rgba(0.38, 0.88, 0.72, 1)
            cr.arc(32, h - 35, 3.2, 0, math.tau)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.96)
            cr.set_font_size(11.5)
            cr.move_to(44, h - 31)
            caption(cr, badge)
