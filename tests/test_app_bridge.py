import json
import os
import sys

# Keep test writes isolated from the desktop settings.
os.environ["GSETTINGS_BACKEND"] = "memory"
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'app'))

from settings_bridge import SettingsBridge, resolve_effective_power_mode, resolve_shimmer_colors

bridge = SettingsBridge()
assert len(bridge.presets) == 6, f'Expected 6 presets, got {len(bridge.presets)}'

new_values = {
    'snell-curve': 0.82,
    'refraction-reach': 31,
    'fresnel-width': 3.4,
    'dock-glass-boost': 1.65,
    'popup-live-backdrop': False,
    'dock-live-backdrop-when-autohide': False,
    'apply-panel-menus': False,
    'apply-overview-glass': False,
    'idle-dock-backdrop': 'keep-dynamic',
}
try:
    assert bridge.apply_preset('aurora-prism')
    snap = bridge.get_snapshot()
    assert snap['preset'] == 'aurora-prism'
    assert snap['top-bar-style'] == 'floating-pill'
    assert snap['shimmer-style'] == 'aurora'
    assert snap['shimmer-sweep-on-touch'] is True

    preset = next(p for p in bridge.presets if p['id'] == 'aurora-prism')
    for key in new_values:
        assert snap[key] == preset['values'][key], key

    for key, value in new_values.items():
        bridge.set_value(key, value, mark_custom=True)
    round_trip = SettingsBridge().get_snapshot()
    for key, value in new_values.items():
        assert round_trip[key] == value, key
        assert type(round_trip[key]) is type(value), key
    assert round_trip['preset'] == 'custom'

    for mode in ('smart-live', 'static-glass', 'css-only', 'keep-dynamic'):
        bridge.set_value('idle-dock-backdrop', mode, mark_custom=False)
        assert bridge.get_snapshot()['idle-dock-backdrop'] == mode

    shim = resolve_shimmer_colors(snap)
    assert shim['mode'] == 1

    bridge.set_value('top-bar-opacity', 0.35, mark_custom=False)
    bridge.set_value('blur-radius', 9, mark_custom=True)
    snap2 = bridge.get_snapshot()
    assert abs(snap2['top-bar-opacity'] - 0.35) < 1e-6
    assert snap2['blur-radius'] == 9
    assert snap2['preset'] == 'custom'

    island_updates = {
        'island-enabled': False,
        'island-activation-enabled': False,
        'island-activation-mode': 'system',
        'island-activation-style': 'liquid',
        'island-activation-duration-ms': 280,
        'island-activation-app-rules': ['org.example.app=none'],
        'island-clock-mode': 'always',
        'island-position': 'center-left',
        'island-enable-mpris': False,
        'island-enable-dbus-api': False,
        'island-glass-refraction': False,
        'island-follow-accent': False,
        'island-compact-max-width': 340,
        'island-enable-notifications': False,
        'island-suppress-system-banner': False,
        'island-pill-glow': False,
        'island-notif-pinned-apps': ['wechat', 'bytedance-feishu'],
        'island-notif-muted-apps': ['notify-send'],
    }
    for k, v in island_updates.items():
        bridge.set_value(k, v, mark_custom=False)
    snap3 = SettingsBridge().get_snapshot()
    for k, v in island_updates.items():
        assert snap3[k] == v, k

    bridge.set_notification_app_rule('QQ.desktop', 'pinned')
    assert 'qq' in bridge.get_snapshot()['island-notif-pinned-apps']
    bridge.set_notification_app_rule('qq', 'muted')
    snap_rules = bridge.get_snapshot()
    assert 'qq' not in snap_rules['island-notif-pinned-apps']
    assert 'qq' in snap_rules['island-notif-muted-apps']
    discovered = bridge.discover_local_apps()
    assert isinstance(discovered, list) and any(item['key'] == 'qq' and item['rule'] == 'muted' for item in discovered)

    # Muted short key must take precedence over pinned dotted key in discover_local_apps too
    bridge.set_value('island-notif-pinned-apps', ['com.qq.im'], mark_custom=False)
    bridge.set_value('island-notif-muted-apps', ['qq'], mark_custom=False)
    if any(item['desktopId'].lower().startswith('qq') for item in bridge.discover_local_apps()):
        qq_item = next(item for item in bridge.discover_local_apps() if item['desktopId'].lower().startswith('qq'))
        assert qq_item['rule'] == 'muted', qq_item

    power = bridge.query_system_power()
    assert 'onBattery' in power and 'powerProfile' in power
    eff = resolve_effective_power_mode(snap2, power)
    assert eff['mode'] in ('touch-only', 'adaptive', 'eco-css', 'paused')

    # New Wave 1-2 modular settings + JSON export/import round-trip (zero clipboard keys)
    modular_updates = {
        'island-enable-osd': False,
        'island-enable-bluetooth': False,
        'island-enable-audio-mixer': False,
        'island-enable-power-events': False,
        'island-enable-usb-mount': False,
        'island-enable-network': True,
        'island-enable-privacy': False,
        'island-enable-downloads': False,
        'island-enable-drop-shelf': False,
        'drop-hub-edge': 'left',
        'drop-hub-offset-left': 25,
        'drop-hub-offset-right': 86,
        'drop-hub-offset-top': 13,
        'drop-hub-hover': False,
        'drop-hub-compact': True,
        'drop-hub-wake': False,
        'drop-hub-delay': 450,
        'drop-hub-auto-remove': True,
        'island-enable-screenshot-card': False,
        'island-enable-lan-share': True,
        'island-notif-otp-copy': False,
        'island-notif-group-by-app': False,
        'island-notif-snooze': False,
        'island-notif-history': False,
        'island-notif-keywords': ['应急', '生产告警'],
        'island-notif-focus-auto': False,
        'island-notif-quick-reply': False,
        'island-enable-quick-tools': False,
        'island-enable-calendar': True,
        'island-enable-weather': True,
        'island-weather-city': 'Tokyo',
        'island-pill-wheel-action': 'track',
        'panel-double-click-action': 'lock',
        'top-bar-smart-adaptive': False,
        'top-bar-borderless': True,
        'apply-system-osds': False,
        'apply-focus-border': True,
        'wallpaper-adaptive-tint': True,
        'auto-day-night-preset': True,
        'reduce-motion': True,
        'island-enable-gsconnect': False,
        'island-enable-sysmon': True,
        'island-enable-automation': False,
        'island-pill-height': 34,
        'island-pill-font-size': 15,
        'island-lyric-marquee': False,
        'island-card-width': 680,
        'island-card-height': 108,
        'island-card-font-size': 16,
        'island-toast-duration-sec': 6,
        'island-card-style': 'frosted-css',
        'light-mode-text-color': 'rgba(20,26,38,0.96)',
        'dark-mode-text-color': 'rgba(243,246,252,0.96)',
        'tutorial-mode': True,
    }
    for k, v in modular_updates.items():
        bridge.set_value(k, v, mark_custom=False)
    exported = bridge.export_config_json()
    bridge.reset_defaults()
    assert bridge.import_config_json(exported)
    imported_snap = bridge.get_snapshot()
    for k, v in modular_updates.items():
        assert imported_snap[k] == v, f'Import mismatch for {k}: {imported_snap[k]} != {v}'
    assert all('clipboard' not in k for k in imported_snap), 'Clipboard keys must not exist'

    # Atomic rejection check: invalid/out-of-range later key must not allow earlier key write
    bridge.reset_defaults()
    bad_payload = json.dumps({
        'island-enable-sysmon': True,
        'island-compact-max-width': 999999999999,
    })
    assert bridge.import_config_json(bad_payload) is False
    assert bridge.get_snapshot()['island-enable-sysmon'] is False
finally:
    bridge.reset_defaults()
    reset = bridge.get_snapshot()
    for key, value in reset.items():
        assert value == bridge.settings.get_default_value(key).unpack(), key
        assert bridge.settings.get_user_value(key) is None, key
    assert reset['idle-dock-backdrop'] == 'smart-live'
    assert reset['island-enabled'] is True
    assert reset['island-card-style'] == 'liquid-glass'
    assert reset['island-weather-city'] == ''
    assert reset['island-clock-mode'] == 'auto'
    assert reset['island-position'] == 'center'
    assert reset['island-compact-max-width'] == 280
    assert reset['island-enable-notifications'] is True
    assert reset['island-suppress-system-banner'] is True
    assert reset['island-pill-glow'] is True
    assert reset['island-notif-pinned-apps'] == []
    assert reset['island-notif-muted-apps'] == []
    assert reset['shimmer-style'] == 'none'
    assert reset['shimmer-intensity'] == 0.0
    assert reset['shimmer-sweep-on-touch'] is False
    assert resolve_shimmer_colors({})['intensity'] == 0.0

    ios27 = next(p for p in bridge.presets if p['id'] == 'ios27-clear')
    assert ios27['values']['shimmer-style'] == 'none'
    assert ios27['values']['shimmer-intensity'] == 0.0
    assert ios27['values']['shimmer-sweep-on-touch'] is False

print('APP_BRIDGE_OK')
