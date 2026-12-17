import json
import math
import os
import subprocess
from pathlib import Path

import gi
gi.require_version('Gio', '2.0')
gi.require_version('GLib', '2.0')
from gi.repository import Gio, GLib

SCHEMA_ID = 'org.gnome.shell.extensions.liquid-glass-studio'
EXT_UUID = 'liquid-glass-studio@lbg2002.github.io'
DBUS_NAME = 'io.github.lbg2002.LiquidGlassStudio'
DBUS_PATH = '/io/github/lbg2002/LiquidGlassStudio'
DBUS_IFACE = 'io.github.lbg2002.LiquidGlassStudio'

def is_bridge_private_key(key):
    return isinstance(key,str) and (key.startswith('island-bridge-') or key in ('island-activation-style-rules','island-activation-duration-rules'))

ROOT_DIR = Path(__file__).resolve().parent.parent
SCHEMA_DIR = ROOT_DIR / 'extension' / 'schemas'
PRESETS_FILE = ROOT_DIR / 'shared' / 'presets.json'

MODE_RANK = {
    'paused': 0,
    'eco-css': 1,
    'touch-only': 2,
    'adaptive': 3,
}


def cap_mode(current_mode: str, cap: str) -> str:
    cur_rank = MODE_RANK.get(current_mode, MODE_RANK['touch-only'])
    cap_rank = MODE_RANK.get(cap, MODE_RANK['touch-only'])
    return current_mode if cur_rank <= cap_rank else cap


def normalize_app_rule_key(raw: str) -> str:
    if not isinstance(raw, str):
        return ''
    key = raw.strip().lower()
    if key.endswith('.desktop'):
        key = key[:-8]
    return key


_BROWSER_KEYWORDS = ('chrome', 'chromium', 'firefox', 'edge', 'msedge', 'brave', 'vivaldi', 'opera', 'zen')
_MEDIA_KEYWORDS = ('sodam', 'qqmusic', 'vlc', 'spotify', 'netease', 'music', 'mpv', 'rhythmbox', 'amberol', 'audacious', 'elisa', 'clementine', 'totem', 'celluloid', 'lollypop')
_CHAT_KEYWORDS = ('qq', 'wechat', 'weixin', 'feishu', 'lark', 'telegram', 'discord', 'slack', 'dingtalk', 'tim', 'thunderbird', 'geary', 'element', 'signal')



def parse_rgba(color_str: str, fallback=(1.0, 1.0, 1.0, 0.22)):
    if not isinstance(color_str, str):
        return fallback
    s = color_str.strip()
    if s.startswith('rgb'):
        inner = s[s.find('(') + 1:s.rfind(')')]
        parts = [p.strip() for p in inner.split(',')]
        if len(parts) >= 3:
            try:
                r = max(0.0, min(255.0, float(parts[0]))) / 255.0
                g = max(0.0, min(255.0, float(parts[1]))) / 255.0
                b = max(0.0, min(255.0, float(parts[2]))) / 255.0
                a = max(0.0, min(1.0, float(parts[3]))) if len(parts) >= 4 else 1.0
                return (r, g, b, a)
            except ValueError:
                return fallback
    if s.startswith('#') and len(s) in (7, 9):
        try:
            r = int(s[1:3], 16) / 255.0
            g = int(s[3:5], 16) / 255.0
            b = int(s[5:7], 16) / 255.0
            a = int(s[7:9], 16) / 255.0 if len(s) == 9 else 1.0
            return (r, g, b, a)
        except ValueError:
            return fallback
    return fallback


def format_rgba(r: float, g: float, b: float, a: float) -> str:
    ri = max(0, min(255, round(r * 255)))
    gi_ = max(0, min(255, round(g * 255)))
    bi = max(0, min(255, round(b * 255)))
    af = max(0.0, min(1.0, float(a)))
    return f'rgba({ri},{gi_},{bi},{af:.2f})'


def resolve_shimmer_colors(cfg: dict) -> dict:
    style = cfg.get('shimmer-style', 'none')
    intensity = max(0.0, min(1.0, float(cfg.get('shimmer-intensity', 0.0))))
    if style == 'none':
        return {'mode': 0, 'primary': (1.0, 1.0, 1.0), 'secondary': (1.0, 1.0, 1.0), 'intensity': 0.0}
    if style == 'crystal':
        return {'mode': 0, 'primary': (1.0, 1.0, 1.0), 'secondary': (0.88, 0.96, 1.0), 'intensity': intensity}
    if style == 'aurora':
        return {'mode': 1, 'primary': (0.45, 0.78, 1.0), 'secondary': (0.78, 0.53, 1.0), 'intensity': intensity}
    if style == 'warm-gold':
        return {'mode': 1, 'primary': (1.0, 0.84, 0.52), 'secondary': (0.95, 0.62, 0.42), 'intensity': intensity}
    if style == 'prism':
        return {'mode': 2, 'primary': (0.55, 0.86, 1.0), 'secondary': (1.0, 0.62, 0.86), 'intensity': intensity}
    p = parse_rgba(cfg.get('shimmer-primary-color', 'rgba(116,199,255,0.95)'))
    s = parse_rgba(cfg.get('shimmer-secondary-color', 'rgba(198,134,255,0.95)'))
    return {'mode': 1, 'primary': p[:3], 'secondary': s[:3], 'intensity': intensity}


def resolve_effective_power_mode(config: dict, power_state: dict) -> dict:
    enabled = bool(config.get('enabled', True))
    render_mode = config.get('render-mode', 'touch-only')
    if render_mode not in MODE_RANK:
        render_mode = 'touch-only'

    battery_auto = bool(config.get('battery-auto-downgrade', True))
    battery_target = config.get('battery-target-mode', 'touch-only')
    if battery_target not in MODE_RANK:
        battery_target = 'touch-only'
    low_threshold = int(config.get('low-battery-threshold', 25))
    low_mode = 'paused' if config.get('low-battery-mode') == 'paused' else 'eco-css'
    respect_ppd = bool(config.get('respect-power-saver', True))

    on_battery = bool(power_state.get('onBattery', False))
    pct = float(power_state.get('batteryPercent', -1))
    profile = str(power_state.get('powerProfile', 'balanced'))

    if not enabled:
        return {'mode': 'paused', 'reason': '已手动暂停液态玻璃效果', 'downgraded': True}

    if respect_ppd and profile == 'power-saver':
        target = 'paused' if (on_battery and low_mode == 'paused') else 'eco-css'
        effective = cap_mode(render_mode, target)
        return {
            'mode': effective,
            'reason': '系统处于省电模式，已自动暂停液态玻璃渲染'
            if effective == 'paused'
            else '系统处于省电模式，已自动降级为纯 CSS 零着色器玻璃',
            'downgraded': effective != render_mode,
        }

    if on_battery and pct >= 0 and pct <= low_threshold:
        effective = cap_mode(render_mode, low_mode)
        return {
            'mode': effective,
            'reason': f'低电量 ({round(pct)}% ≤ {low_threshold}%)，自动降级为'
            + ('暂停渲染' if effective == 'paused' else '纯 CSS 省电玻璃'),
            'downgraded': effective != render_mode,
        }

    if on_battery and battery_auto:
        effective = cap_mode(render_mode, battery_target)
        if effective != render_mode:
            labels = {'touch-only': '触碰即渲模式', 'eco-css': '纯 CSS 省电模式', 'paused': '暂停模式'}
            return {
                'mode': effective,
                'reason': f'电池供电中，自动限制为{labels.get(effective, effective)}',
                'downgraded': True,
            }

    labels = {
        'touch-only': '触碰即渲 · 闲置零渲染（默认低功耗）',
        'adaptive': '智能动态折射 · 全时液态玻璃',
        'eco-css': '纯 CSS 省电玻璃 · 零着色器开销',
        'paused': '已暂停渲染',
    }
    prefix = '电池供电' if on_battery else '交流电源'
    return {
        'mode': render_mode,
        'reason': f'{prefix} · {labels.get(render_mode, render_mode)}',
        'downgraded': False,
    }


class SettingsBridge:
    def __init__(self):
        self.schema_source = Gio.SettingsSchemaSource.new_from_directory(
            str(SCHEMA_DIR),
            Gio.SettingsSchemaSource.get_default(),
            False,
        )
        schema = self.schema_source.lookup(SCHEMA_ID, False)
        if schema is None:
            raise RuntimeError(f'Cannot find compiled GSettings schema {SCHEMA_ID} in {SCHEMA_DIR}')
        self.settings = Gio.Settings.new_full(schema, None, None)
        self.presets = self._load_presets()
        self.suppress_custom_mark = False

    def _load_presets(self) -> list:
        with open(PRESETS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get('presets', [])

    def get_snapshot(self) -> dict:
        s = self.settings
        return {
            'enabled': s.get_boolean('enabled'),
            'popup-live-backdrop': s.get_boolean('popup-live-backdrop'),
            'dock-live-backdrop-when-autohide': s.get_boolean('dock-live-backdrop-when-autohide'),
            'apply-panel-menus': s.get_boolean('apply-panel-menus'),
            'apply-overview-glass': s.get_boolean('apply-overview-glass'),
            'snell-curve': s.get_double('snell-curve'),
            'refraction-reach': s.get_int('refraction-reach'),
            'fresnel-width': s.get_double('fresnel-width'),
            'dock-glass-boost': s.get_double('dock-glass-boost'),
            'preset': s.get_string('preset'),
            'render-mode': s.get_string('render-mode'),
            'idle-cooldown-ms': s.get_int('idle-cooldown-ms'),
            'idle-dock-backdrop': s.get_string('idle-dock-backdrop'),
            'touch-upgrade-dock-refraction': s.get_boolean('touch-upgrade-dock-refraction'),
            'battery-auto-downgrade': s.get_boolean('battery-auto-downgrade'),
            'battery-target-mode': s.get_string('battery-target-mode'),
            'low-battery-threshold': s.get_int('low-battery-threshold'),
            'low-battery-mode': s.get_string('low-battery-mode'),
            'respect-power-saver': s.get_boolean('respect-power-saver'),
            'sync-blur-my-shell': s.get_boolean('sync-blur-my-shell'),
            'apply-dock': s.get_boolean('apply-dock'),
            'apply-dock-icons': s.get_boolean('apply-dock-icons'),
            'apply-dock-preview': s.get_boolean('apply-dock-preview'),
            'apply-notifications': s.get_boolean('apply-notifications'),
            'apply-notification-center': s.get_boolean('apply-notification-center'),
            'apply-quick-settings': s.get_boolean('apply-quick-settings'),
            'apply-top-bar': s.get_boolean('apply-top-bar'),
            'top-bar-style': s.get_string('top-bar-style'),
            'top-bar-borderless': s.get_boolean('top-bar-borderless'),
            'top-bar-touch-liquid': s.get_boolean('top-bar-touch-liquid'),
            'top-bar-tint-color': s.get_string('top-bar-tint-color'),
            'top-bar-opacity': s.get_double('top-bar-opacity'),
            'dock-preserve-tint': s.get_boolean('dock-preserve-tint'),
            'refraction-strength': s.get_double('refraction-strength'),
            'blur-radius': s.get_int('blur-radius'),
            'bezel-width': s.get_int('bezel-width'),
            'glass-thickness': s.get_double('glass-thickness'),
            'rim-spread': s.get_double('rim-spread'),
            'rgb-fringing': s.get_double('rgb-fringing'),
            'fresnel-gloss': s.get_double('fresnel-gloss'),
            'fresnel-angle': s.get_int('fresnel-angle'),
            'specular-strength': s.get_double('specular-strength'),
            'edge-border': s.get_double('edge-border'),
            'edge-glow': s.get_double('edge-glow'),
            'tint-strength': s.get_double('tint-strength'),
            'tint-color': s.get_string('tint-color'),
            'dark-mode-tint-color': s.get_string('dark-mode-tint-color'),
            'light-mode-text-color': s.get_string('light-mode-text-color'),
            'dark-mode-text-color': s.get_string('dark-mode-text-color'),
            'adaptive-theme-tint': s.get_boolean('adaptive-theme-tint'),
            'tutorial-mode': s.get_boolean('tutorial-mode'),
            'shimmer-style': s.get_string('shimmer-style'),
            'shimmer-primary-color': s.get_string('shimmer-primary-color'),
            'shimmer-secondary-color': s.get_string('shimmer-secondary-color'),
            'shimmer-intensity': s.get_double('shimmer-intensity'),
            'shimmer-sweep-on-touch': s.get_boolean('shimmer-sweep-on-touch'),
            'shimmer-sweep-duration-ms': s.get_int('shimmer-sweep-duration-ms'),
            'shimmer-band-width': s.get_double('shimmer-band-width'),
            'corner-radius': s.get_int('corner-radius'),
            'frost-noise': s.get_double('frost-noise'),
            'hover-specular-follow': s.get_boolean('hover-specular-follow'),
            'hover-scale': s.get_double('hover-scale'),
            'press-scale': s.get_double('press-scale'),
            'press-refraction-boost': s.get_double('press-refraction-boost'),
            'spring-duration-ms': s.get_int('spring-duration-ms'),
            'island-enabled': s.get_boolean('island-enabled'),
            'island-activation-enabled': s.get_boolean('island-activation-enabled'),
            'island-activation-mode': s.get_string('island-activation-mode'),
            'island-activation-style': s.get_string('island-activation-style'),
            'island-activation-duration-ms': s.get_int('island-activation-duration-ms'),
            'island-activation-app-rules': list(s.get_strv('island-activation-app-rules')),
            'island-clock-mode': s.get_string('island-clock-mode'),
            'island-position': s.get_string('island-position'),
            'island-enable-mpris': s.get_boolean('island-enable-mpris'),
            'island-enable-dbus-api': s.get_boolean('island-enable-dbus-api'),
            'island-glass-refraction': s.get_boolean('island-glass-refraction'),
            'island-card-style': s.get_string('island-card-style'),
            'island-follow-accent': s.get_boolean('island-follow-accent'),
            'island-compact-max-width': s.get_int('island-compact-max-width'),
            'island-pill-height': s.get_int('island-pill-height'),
            'island-pill-font-size': s.get_int('island-pill-font-size'),
            'island-lyric-marquee': s.get_boolean('island-lyric-marquee'),
            'island-card-width': s.get_int('island-card-width'),
            'island-card-height': s.get_int('island-card-height'),
            'island-card-font-size': s.get_int('island-card-font-size'),
            'island-toast-duration-sec': s.get_int('island-toast-duration-sec'),
            'island-enable-notifications': s.get_boolean('island-enable-notifications'),
            'island-suppress-system-banner': s.get_boolean('island-suppress-system-banner'),
            'island-pill-glow': s.get_boolean('island-pill-glow'),
            'island-notif-pinned-apps': list(s.get_strv('island-notif-pinned-apps')),
            'island-notif-muted-apps': list(s.get_strv('island-notif-muted-apps')),
            'island-enable-osd': s.get_boolean('island-enable-osd'),
            'island-enable-bluetooth': s.get_boolean('island-enable-bluetooth'),
            'island-enable-audio-mixer': s.get_boolean('island-enable-audio-mixer'),
            'island-enable-power-events': s.get_boolean('island-enable-power-events'),
            'island-enable-usb-mount': s.get_boolean('island-enable-usb-mount'),
            'island-enable-network': s.get_boolean('island-enable-network'),
            'island-enable-privacy': s.get_boolean('island-enable-privacy'),
            'island-enable-downloads': s.get_boolean('island-enable-downloads'),
            'island-enable-drop-shelf': s.get_boolean('island-enable-drop-shelf'),
            'drop-hub-hover': s.get_boolean('drop-hub-hover'),
            'drop-hub-wake': s.get_boolean('drop-hub-wake'),
            'drop-hub-compact': s.get_boolean('drop-hub-compact'),
            'drop-hub-delay': s.get_int('drop-hub-delay'),
            'drop-hub-offset-left': s.get_int('drop-hub-offset-left'),
            'drop-hub-offset-right': s.get_int('drop-hub-offset-right'),
            'drop-hub-offset-top': s.get_int('drop-hub-offset-top'),
            'drop-hub-expiry': s.get_string('drop-hub-expiry'),
            'drop-hub-edge': s.get_string('drop-hub-edge'),
            'drop-hub-auto-remove': s.get_boolean('drop-hub-auto-remove'),
            'island-enable-screenshot-card': s.get_boolean('island-enable-screenshot-card'),
            'island-enable-lan-share': s.get_boolean('island-enable-lan-share'),
            'island-notif-otp-copy': s.get_boolean('island-notif-otp-copy'),
            'island-notif-group-by-app': s.get_boolean('island-notif-group-by-app'),
            'island-notif-snooze': s.get_boolean('island-notif-snooze'),
            'island-notif-history': s.get_boolean('island-notif-history'),
            'island-notif-keywords': list(s.get_strv('island-notif-keywords')),
            'island-notif-focus-auto': s.get_boolean('island-notif-focus-auto'),
            'island-notif-quick-reply': s.get_boolean('island-notif-quick-reply'),
            'island-enable-quick-tools': s.get_boolean('island-enable-quick-tools'),
            'island-overlay-monitor': s.get_string('island-overlay-monitor'),
            'island-pinplan': s.get_boolean('island-pinplan'),
            'island-enable-calendar': s.get_boolean('island-enable-calendar'),
            'island-enable-weather': s.get_boolean('island-enable-weather'),
            'island-weather-city': s.get_string('island-weather-city'),
            'island-idle-style': 'whale' if s.get_string('island-idle-style') == 'fish' else s.get_string('island-idle-style'),
            'island-signature-text': s.get_string('island-signature-text'),
            'island-signature-color': s.get_string('island-signature-color'),
            'island-signature-bold': s.get_boolean('island-signature-bold'),
            'island-whale-period-sec': s.get_int('island-whale-period-sec'),
            'island-weather-compact': s.get_boolean('island-weather-compact'),
            'island-weather-show-city': s.get_boolean('island-weather-show-city'),
            'island-expand-trigger': s.get_string('island-expand-trigger'),
            'island-animation-style': s.get_string('island-animation-style'),
            'island-animation-duration-ms': s.get_int('island-animation-duration-ms'),
            'island-weather-left': s.get_string('island-weather-left'),
            'island-weather-right': s.get_string('island-weather-right'),
            'island-weather-card-mode': s.get_string('island-weather-card-mode'),
            'island-weather-solar-tint': s.get_boolean('island-weather-solar-tint'),
            'island-weather-source': s.get_string('island-weather-source'),
            'island-weather-interval-min': s.get_int('island-weather-interval-min'),
            'island-pill-wheel-action': s.get_string('island-pill-wheel-action'),
            'panel-double-click-action': s.get_string('panel-double-click-action'),
            'top-bar-smart-adaptive': s.get_boolean('top-bar-smart-adaptive'),
            'apply-system-osds': s.get_boolean('apply-system-osds'),
            'apply-focus-border': s.get_boolean('apply-focus-border'),
            'wallpaper-adaptive-tint': s.get_boolean('wallpaper-adaptive-tint'),
            'auto-day-night-preset': s.get_boolean('auto-day-night-preset'),
            'reduce-motion': s.get_boolean('reduce-motion'),
            'island-enable-gsconnect': s.get_boolean('island-enable-gsconnect'),
            'island-enable-sysmon': s.get_boolean('island-enable-sysmon'),
            'weather-favorites': s.get_strv('weather-favorites'),
            'island-private-sharing': s.get_boolean('island-private-sharing'),
            'island-focus-apps': s.get_string('island-focus-apps'),
            'island-private-notifications': s.get_boolean('island-private-notifications'),
            'island-enable-automation': s.get_boolean('island-enable-automation'),
        }

    def set_value(self, key: str, value, mark_custom: bool = False):
        if is_bridge_private_key(key):
            raise ValueError('Use dedicated integration settings')
        if isinstance(value, bool):
            self.settings.set_boolean(key, value)
        elif isinstance(value, int):
            self.settings.set_int(key, value)
        elif isinstance(value, float):
            self.settings.set_double(key, value)
        elif isinstance(value, str):
            self.settings.set_string(key, value)
        elif isinstance(value, (list, tuple)):
            self.settings.set_strv(key, [str(x) for x in value])
        if mark_custom and not self.suppress_custom_mark:
            if self.settings.get_string('preset') != 'custom':
                self.settings.set_string('preset', 'custom')

    def set_notification_app_rule(self, app_key: str, mode: str) -> str:
        norm = normalize_app_rule_key(app_key)
        if not norm:
            return ''
        pinned = [k for k in (normalize_app_rule_key(x) for x in self.settings.get_strv('island-notif-pinned-apps')) if k and k != norm]
        muted = [k for k in (normalize_app_rule_key(x) for x in self.settings.get_strv('island-notif-muted-apps')) if k and k != norm]
        if mode == 'pinned':
            pinned.append(norm)
        elif mode == 'muted':
            muted.append(norm)
        self.settings.set_strv('island-notif-pinned-apps', list(dict.fromkeys(pinned)))
        self.settings.set_strv('island-notif-muted-apps', list(dict.fromkeys(muted)))
        return norm

    def discover_local_apps(self) -> list:
        pinned_set = {normalize_app_rule_key(x) for x in self.settings.get_strv('island-notif-pinned-apps') if normalize_app_rule_key(x)}
        muted_set = {normalize_app_rule_key(x) for x in self.settings.get_strv('island-notif-muted-apps') if normalize_app_rule_key(x)}

        discovered = []
        seen_keys = set()
        cat_labels = {
            'media': '媒体播放器（MPRIS / 音频）',
            'chat': '即时通讯 / 通知重点应用',
            'browser': '网页浏览器（支持网页媒体识别）',
            'custom': '自定义规则',
            'other': '本地桌面应用',
        }

        try:
            infos = Gio.AppInfo.get_all()
        except Exception:
            infos = []

        for info in infos:
            try:
                if not info.should_show():
                    continue
                desktop_id = info.get_id() or ''
                lower_id = desktop_id.lower()
                if not desktop_id or lower_id.endswith('.bak'):
                    continue
                if lower_id.startswith('chrome-') and lower_id.endswith('-default.desktop'):
                    continue
                key = normalize_app_rule_key(desktop_id)
                if not key or key in seen_keys:
                    continue

                last_seg = key.split('.')[-1] if '.' in key else key
                name = (info.get_display_name() or info.get_name() or key).strip()
                cats = (info.get_categories() or '').lower() if hasattr(info, 'get_categories') else ''
                hay = f'{key} {name.lower()} {cats}'

                if 'webbrowser' in cats or any(w in hay for w in _BROWSER_KEYWORDS):
                    cat = 'browser'
                elif 'audiovideo' in cats or 'audio' in cats or 'music' in cats or any(w in hay for w in _MEDIA_KEYWORDS):
                    cat = 'media'
                elif 'instantmessaging' in cats or 'chat' in cats or 'email' in cats or any(w in hay for w in _CHAT_KEYWORDS):
                    cat = 'chat'
                else:
                    cat = 'other'

                rule = 'default'
                matched_rule_key = key
                candidates = [key]
                if last_seg and last_seg != key:
                    candidates.append(last_seg)
                if name.lower() not in candidates:
                    candidates.append(name.lower())

                # Match muted across all candidates before pinned, mirroring Shell classifyNotificationApp()
                for rule_mode, rule_set in (('muted', muted_set), ('pinned', pinned_set)):
                    hit = next((c for c in candidates if c in rule_set), None)
                    if hit is None:
                        for entry in rule_set:
                            if '.' in entry and entry.split('.')[-1] in candidates:
                                hit = entry
                                break
                    if hit is not None:
                        rule = rule_mode
                        matched_rule_key = hit
                        break

                if cat == 'other' and rule == 'default':
                    continue

                seen_keys.add(key)
                seen_keys.add(last_seg)
                gicon = info.get_icon()
                discovered.append({
                    'key': matched_rule_key,
                    'desktopId': desktop_id,
                    'name': name,
                    'category': cat,
                    'categoryLabel': cat_labels[cat],
                    'gicon': gicon,
                    'rule': rule,
                })
            except Exception:
                continue

        # Append manual/custom rule entries that don't match an installed .desktop entry
        for mode, rule_set in (('pinned', pinned_set), ('muted', muted_set)):
            for rkey in sorted(rule_set):
                if rkey in seen_keys:
                    continue
                seen_keys.add(rkey)
                discovered.append({
                    'key': rkey,
                    'desktopId': '',
                    'name': rkey,
                    'category': 'custom',
                    'categoryLabel': cat_labels['custom'],
                    'gicon': None,
                    'rule': mode,
                })

        order = {'media': 1, 'chat': 2, 'browser': 3, 'custom': 4, 'other': 5}
        discovered.sort(key=lambda item: (0 if item['rule'] != 'default' else 1, order.get(item['category'], 9), item['name'].lower()))
        return discovered

    def apply_preset(self, preset_id: str) -> bool:
        target = next((p for p in self.presets if p['id'] == preset_id), None)
        if not target:
            return False
        self.suppress_custom_mark = True
        try:
            for k, v in target['values'].items():
                if is_bridge_private_key(k):
                    continue
                self.set_value(k, v, mark_custom=False)
            self.settings.set_string('preset', preset_id)
        finally:
            self.suppress_custom_mark = False
        return True

    def reset_defaults(self):
        self.suppress_custom_mark = True
        try:
            schema = self.schema_source.lookup(SCHEMA_ID, False)
            if schema.has_key('island-bridge-enabled'):
                self.settings.set_boolean('island-bridge-enabled', False)
            for key in schema.list_keys():
                if key in ('bms-backup-json', 'runtime-status-json'):
                    continue
                self.settings.reset(key)
        finally:
            self.suppress_custom_mark = False

    def get_default_value(self, key: str):
        variant = self.settings.get_default_value(key)
        return variant.unpack() if variant is not None else None

    def reset_key(self, key: str, mark_custom: bool = True):
        self.settings.reset(key)
        if mark_custom and not self.suppress_custom_mark:
            if self.settings.get_string('preset') != 'custom':
                self.settings.set_string('preset', 'custom')

    def apply_quick_adjust(self, updates: dict, mark_custom: bool = True):
        self.suppress_custom_mark = True
        try:
            for key, value in updates.items():
                self.set_value(key, value, mark_custom=False)
        finally:
            self.suppress_custom_mark = False
        if mark_custom and not self.suppress_custom_mark:
            if self.settings.get_string('preset') != 'custom':
                self.settings.set_string('preset', 'custom')

    def export_config_json(self) -> str:
        return json.dumps({k:v for k,v in self.get_snapshot().items() if not is_bridge_private_key(k)}, ensure_ascii=False, indent=2)

    def import_config_json(self, raw_json: str) -> bool:
        try:
            data = json.loads(raw_json)
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        schema = self.schema_source.lookup(SCHEMA_ID, False)
        if schema is None:
            return False

        choices = {
            'island-weather-source': ('auto','open-meteo','nmc','wttr'),
            'island-weather-card-mode': ('auto','weekly','hourly','current'),
            'island-idle-style': ('fish','whale','weather','hidden','wave','signature','minimal'),
            'island-expand-trigger': ('hover','click'),
            'island-animation-style': ('spring','fluid','smooth','fade','none'),
        }
        validated = []
        for key, val in data.items():
            if key in ('bms-backup-json', 'runtime-status-json') or is_bridge_private_key(key) or not schema.has_key(key):
                continue
            if key in choices and val not in choices[key]:
                return False
            schema_key = schema.get_key(key)
            vtype = schema_key.get_value_type().dup_string()
            try:
                if vtype == 'b':
                    if not isinstance(val, bool):
                        return False
                    variant = GLib.Variant.new_boolean(val)
                elif vtype == 'i':
                    if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                        return False
                    iv = int(round(val))
                    if iv < -2147483648 or iv > 2147483647:
                        return False
                    variant = GLib.Variant.new_int32(iv)
                elif vtype == 'd':
                    if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                        return False
                    variant = GLib.Variant.new_double(float(val))
                elif vtype == 's':
                    if not isinstance(val, str):
                        return False
                    variant = GLib.Variant.new_string(val)
                elif vtype == 'as':
                    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                        return False
                    variant = GLib.Variant.new_strv(val)
                else:
                    return False
                if not schema_key.range_check(variant):
                    return False
            except Exception:
                return False
            validated.append((key, variant))

        if not validated:
            return False
        pending = Gio.Settings.new_full(schema, None, None)
        pending.delay()
        try:
            for key, variant in validated:
                if not pending.set_value(key, variant):
                    pending.revert()
                    return False
            pending.apply()
        except Exception:
            pending.revert()
            return False
        return True

    def is_shell_hook_installed(self) -> bool:
        marker = '# >>> liquid-ctl shell-hook >>>'
        for name in ('.bashrc', '.zshrc'):
            rc = Path.home() / name
            if rc.is_file() and marker in rc.read_text(encoding='utf-8', errors='ignore'):
                return True
        return False

    def set_shell_hook_installed(self, enabled: bool) -> bool:
        ctl = ROOT_DIR / 'bin' / 'liquid-ctl'
        cmd = 'hook-install' if enabled else 'hook-uninstall'
        try:
            proc = subprocess.run([str(ctl), cmd], capture_output=True, text=True, timeout=4)
            return proc.returncode == 0
        except Exception:
            return False

    def query_system_power(self) -> dict:
        state = {
            'onBattery': False,
            'hasBattery': False,
            'batteryPercent': -1.0,
            'powerProfile': 'balanced',
        }
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            upower = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                'org.freedesktop.UPower', '/org/freedesktop/UPower',
                'org.freedesktop.UPower', None
            )
            on_bat = upower.get_cached_property('OnBattery')
            if on_bat is not None:
                state['onBattery'] = bool(on_bat.unpack())

            dev = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                'org.freedesktop.UPower', '/org/freedesktop/UPower/devices/DisplayDevice',
                'org.freedesktop.UPower.Device', None
            )
            present = dev.get_cached_property('IsPresent')
            pct = dev.get_cached_property('Percentage')
            state['hasBattery'] = bool(present.unpack()) if present is not None else False
            if state['hasBattery'] and pct is not None:
                state['batteryPercent'] = float(pct.unpack())

            ppd = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                'org.freedesktop.UPower.PowerProfiles', '/org/freedesktop/UPower/PowerProfiles',
                'org.freedesktop.UPower.PowerProfiles', None
            )
            prof = ppd.get_cached_property('ActiveProfile')
            if prof is not None:
                state['powerProfile'] = str(prof.unpack())
        except Exception:
            pass
        return state

    def call_extension_dbus(self, method: str):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            res = bus.call_sync(
                DBUS_NAME,
                DBUS_PATH,
                DBUS_IFACE,
                method,
                None,
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            return res.unpack()[0]
        except Exception:
            return None

    def get_extension_infos(self) -> dict:
        uuids = [
            EXT_UUID,
            'dash-to-dock@micxgx.gmail.com',
            'blur-my-shell@aunetx',
            'dock-hover-preview@kaleabcodes.dev',
        ]
        result = {}
        for uuid in uuids:
            info = {'installed': False, 'active': False, 'state': '未安装'}
            try:
                proc = subprocess.run(
                    ['gnome-extensions', 'info', uuid],
                    capture_output=True, text=True, timeout=2
                )
                if proc.returncode == 0:
                    info['installed'] = True
                    out = proc.stdout
                    is_active = ('ACTIVE' in out) or ('状态: ACTIVE' in out)
                    info['active'] = is_active
                    info['state'] = '运行中' if is_active else '已安装（未启用）'
            except Exception:
                info['state'] = '无法确认'
            result[uuid] = info
        return result

    def get_runtime_status(self) -> dict:
        raw = self.call_extension_dbus('GetRuntimeStatus')
        if isinstance(raw, str):
            try:
                data = json.loads(raw)
                data['dbusConnected'] = True
                return data
            except json.JSONDecodeError:
                pass

        power_state = self.query_system_power()
        cfg = self.get_snapshot()
        eff = resolve_effective_power_mode(cfg, power_state)
        bms_schema_ok = (
            Path.home() / '.local/share/gnome-shell/extensions/blur-my-shell@aunetx/schemas/gschemas.compiled'
        ).exists()
        return {
            'extensionActive': False,
            'dbusConnected': False,
            'effectiveMode': eff['mode'],
            'reason': eff['reason'],
            'downgraded': eff['downgraded'],
            'onBattery': power_state['onBattery'],
            'hasBattery': power_state['hasBattery'],
            'batteryPercent': power_state['batteryPercent'],
            'powerProfile': power_state['powerProfile'],
            'activeEffects': 0,
            'boundActors': 0,
            'dockDetected': False,
            'previewDetected': False,
            'bmsAvailable': bms_schema_ok,
            'bmsSynced': False,
            'island': {
                'active': False,
                'count': 0,
                'clockRelocated': False,
                'currentTitle': '',
                'sourceLabel': '',
                'mprisEnabled': bool(cfg.get('island-enable-mpris', True)),
                'dbusApiEnabled': bool(cfg.get('island-enable-dbus-api', True)),
                'notificationsEnabled': bool(cfg.get('island-enable-notifications', True)),
                'unreadNotifications': 0,
            },
        }

    def send_test_notification(self) -> bool:
        res = self.call_extension_dbus('SendTestNotification')
        if res is True:
            return True
        try:
            subprocess.Popen([
                'notify-send',
                '-a', 'Liquid Shell',
                'Liquid Shell · 效果测试',
                '将鼠标悬停或点击此通知横幅，即可触发 iOS 27 液态玻璃折射与高光反馈。',
            ])
            return True
        except Exception:
            return False

    def send_test_island(self) -> bool:
        res = self.call_extension_dbus('SendTestIsland')
        if res is True:
            return True
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            reply = bus.call_sync(
                'io.github.lbg2002.LiquidShell',
                '/io/github/lbg2002/LiquidShell/Island',
                'io.github.lbg2002.LiquidShell.Island',
                'SendTestActivity',
                None,
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            return bool(reply.unpack()[0])
        except Exception:
            return False

    def enable_extension(self) -> tuple[bool, str]:
        try:
            proc = subprocess.run(
                ['gnome-extensions', 'enable', EXT_UUID],
                capture_output=True, text=True, timeout=3
            )
            if proc.returncode == 0:
                return True, '已启用 GNOME 扩展'
            err = (proc.stderr or proc.stdout).strip()
            return False, err or 'GNOME Shell 尚未索引新扩展，请注销并重新登录后生效'
        except Exception as exc:
            return False, str(exc)
