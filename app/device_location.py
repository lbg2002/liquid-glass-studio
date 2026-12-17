"""Device-level geolocation probe via GeoClue2 D-Bus and /etc/geolocation."""

from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

import gi

gi.require_version('Gio', '2.0')
gi.require_version('GLib', '2.0')
from gi.repository import Gio, GLib

GEOCLUE_BUS = 'org.freedesktop.GeoClue2'
GEOCLUE_MANAGER_PATH = '/org/freedesktop/GeoClue2/Manager'
GEOCLUE_MANAGER_IFACE = 'org.freedesktop.GeoClue2.Manager'
GEOCLUE_CLIENT_IFACE = 'org.freedesktop.GeoClue2.Client'
GEOCLUE_LOCATION_IFACE = 'org.freedesktop.GeoClue2.Location'
DBUS_PROPS_IFACE = 'org.freedesktop.DBus.Properties'


def is_system_location_enabled() -> bool:
    try:
        src = Gio.SettingsSchemaSource.get_default()
        if src is None or src.lookup('org.gnome.system.location', True) is None:
            return False
        s = Gio.Settings.new('org.gnome.system.location')
        return bool(s.get_boolean('enabled'))
    except Exception:
        return False


def set_system_location_enabled(enabled: bool) -> bool:
    try:
        src = Gio.SettingsSchemaSource.get_default()
        if src is None or src.lookup('org.gnome.system.location', True) is None:
            return False
        s = Gio.Settings.new('org.gnome.system.location')
        s.set_boolean('enabled', bool(enabled))
        Gio.Settings.sync()
        return True
    except Exception:
        return False


def parse_static_geolocation(text: str) -> Optional[dict]:
    if not isinstance(text, str) or not text.strip():
        return None
    nums: list[float] = []
    for raw in text.splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        try:
            val = float(line)
        except ValueError:
            return None
        nums.append(val)
        if len(nums) == 2:
            break
    if len(nums) < 2:
        return None
    lat, lon = nums
    if abs(lat) > 90.0 or abs(lon) > 180.0:
        return None
    return {'lat': lat, 'lon': lon, 'desc': ''}


def _clean_cn_suffix(name: str) -> str:
    s = str(name or '').strip()
    for suf in ('特别行政区', '自治区', '省', '市', '区', '县'):
        if s.endswith(suf) and len(s) > len(suf):
            return s[:-len(suf)]
    return s


def parse_reverse_geocode(data: dict, lat: float, lon: float) -> Optional[dict]:
    if not isinstance(data, dict):
        return None
    addr = data.get('address') or {}
    if not isinstance(addr, dict):
        addr = {}
    country = str(addr.get('country_code') or '').upper()
    province = str(addr.get('state') or addr.get('province') or addr.get('region') or '').strip()
    municipality = str(addr.get('city') or addr.get('town') or addr.get('municipality') or '').strip()
    district = str(
        addr.get('city_district') or addr.get('district') or addr.get('county') or addr.get('suburb') or ''
    ).strip()
    locality = district or municipality or str(addr.get('village') or data.get('name') or '').strip()

    if province and municipality and _clean_cn_suffix(province) != _clean_cn_suffix(municipality):
        display = f'{province} · {municipality}'
    else:
        primary = municipality or province
        extra = district if (district and _clean_cn_suffix(district) != _clean_cn_suffix(primary)) else ''
        display = ' · '.join(p for p in (primary, extra) if p)

    if not display:
        display = str(data.get('name') or '').strip() or f'{lat:.2f},{lon:.2f}'

    return {
        'lat': float(lat),
        'lon': float(lon),
        'city': display,
        'municipality': municipality or province,
        'district': locality,
        'province': province,
        'country': country,
    }


def reverse_geocode(lat: float, lon: float, timeout_sec: float = 4.0) -> Optional[dict]:
    url = (
        'https://nominatim.openstreetmap.org/reverse?'
        + urllib.parse.urlencode({
            'format': 'jsonv2',
            'lat': f'{lat:.6f}',
            'lon': f'{lon:.6f}',
            'zoom': '10',
            'accept-language': 'zh-CN',
        })
    )
    req = urllib.request.Request(
        url,
        headers={'User-Agent': 'LiquidGlassStudio/3.2 (Linux; GeoClue2)'},
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        data = json.loads(resp.read(524288).decode('utf-8', 'replace'))
    return parse_reverse_geocode(data, lat, lon)


def _probe_geoclue_dbus(timeout_sec: float) -> Optional[dict]:
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    res = bus.call_sync(
        GEOCLUE_BUS,
        GEOCLUE_MANAGER_PATH,
        GEOCLUE_MANAGER_IFACE,
        'GetClient',
        None,
        GLib.VariantType('(o)'),
        Gio.DBusCallFlags.NONE,
        3000,
        None,
    )
    client_path = res.unpack()[0]
    if not client_path:
        return None

    loc_path_holder: list[str] = []
    done = threading.Event()
    sub_id = 0
    try:
        for prop_name, variant in (
            ('DesktopId', GLib.Variant('s', 'org.gnome.Shell')),
            ('RequestedAccuracyLevel', GLib.Variant('u', 6)),
        ):
            bus.call_sync(
                GEOCLUE_BUS,
                client_path,
                DBUS_PROPS_IFACE,
                'Set',
                GLib.Variant('(ssv)', (GEOCLUE_CLIENT_IFACE, prop_name, variant)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )

        def on_signal(_conn, _sender, _obj, _iface, _sig, params):
            try:
                _, new_path = params.unpack()
                if new_path and new_path != '/':
                    loc_path_holder.append(new_path)
                    done.set()
            except Exception:
                pass

        sub_id = bus.signal_subscribe(
            GEOCLUE_BUS,
            GEOCLUE_CLIENT_IFACE,
            'LocationUpdated',
            client_path,
            None,
            Gio.DBusSignalFlags.NONE,
            on_signal,
        )

        bus.call_sync(
            GEOCLUE_BUS,
            client_path,
            GEOCLUE_CLIENT_IFACE,
            'Start',
            None,
            None,
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )

        existing = bus.call_sync(
            GEOCLUE_BUS,
            client_path,
            DBUS_PROPS_IFACE,
            'Get',
            GLib.Variant('(ss)', (GEOCLUE_CLIENT_IFACE, 'Location')),
            GLib.VariantType('(v)'),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        ).unpack()[0]
        if existing and existing != '/':
            loc_path_holder.append(existing)
            done.set()
        else:
            # Drive GLib main context briefly while waiting for DBus signal on this worker thread.
            ctx = GLib.MainContext.default()
            deadline = GLib.get_monotonic_time() + int(timeout_sec * 1_000_000)
            while not done.is_set() and GLib.get_monotonic_time() < deadline:
                if ctx.pending():
                    ctx.iteration(False)
                else:
                    done.wait(0.05)

        if not loc_path_holder:
            return None

        loc_path = loc_path_holder[0]
        props = bus.call_sync(
            GEOCLUE_BUS,
            loc_path,
            DBUS_PROPS_IFACE,
            'GetAll',
            GLib.Variant('(s)', (GEOCLUE_LOCATION_IFACE,)),
            GLib.VariantType('(a{sv})'),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        ).unpack()[0]
        lat = float(props.get('Latitude'))
        lon = float(props.get('Longitude'))
        desc = str(props.get('Description') or '').strip()
        return {'lat': lat, 'lon': lon, 'desc': desc}
    finally:
        if sub_id:
            try:
                bus.signal_unsubscribe(sub_id)
            except Exception:
                pass
        try:
            bus.call_sync(
                GEOCLUE_BUS,
                client_path,
                GEOCLUE_CLIENT_IFACE,
                'Stop',
                None,
                None,
                Gio.DBusCallFlags.NO_AUTO_START,
                1500,
                None,
            )
        except Exception:
            pass


def probe_device_location(timeout_sec: float = 5.0) -> dict:
    """Return {'ok': bool, 'source': str, 'lat': float, 'lon': float, 'city': str, 'error': str}."""
    sys_enabled = is_system_location_enabled()
    raw = None
    source = ''
    err = ''
    try:
        raw = _probe_geoclue_dbus(timeout_sec)
        if raw is not None:
            source = 'geoclue2'
    except Exception as exc:
        err = str(exc)

    if raw is None:
        try:
            geo_file = Path('/etc/geolocation')
            if geo_file.is_file():
                raw = parse_static_geolocation(geo_file.read_text(encoding='utf-8', errors='ignore'))
                if raw is not None:
                    source = 'static-file'
        except Exception:
            pass

    if raw is None:
        if not sys_enabled:
            return {
                'ok': False,
                'systemEnabled': False,
                'error': '系统「位置服务」未开启，请先点击开启后再检测设备位置',
            }
        return {
            'ok': False,
            'systemEnabled': True,
            'error': err or 'GeoClue2 暂未返回设备坐标（请检查网络/Wi-Fi 定位或 /etc/geolocation）',
        }

    lat, lon = raw['lat'], raw['lon']
    resolved = None
    try:
        resolved = reverse_geocode(lat, lon)
    except Exception:
        resolved = None

    city = (resolved or {}).get('city') or raw.get('desc') or f'{lat:.2f},{lon:.2f}'
    return {
        'ok': True,
        'systemEnabled': sys_enabled,
        'source': source,
        'lat': lat,
        'lon': lon,
        'city': city,
        'province': (resolved or {}).get('province', ''),
        'district': (resolved or {}).get('district', ''),
        'country': (resolved or {}).get('country', ''),
    }
