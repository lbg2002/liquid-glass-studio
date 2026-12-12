"""On-demand NMC station selector; no network activity until the user loads a province."""
import json
import re
from gi.repository import Adw, Gio, Gtk

PROVINCES = [["北京","ABJ"],["天津","ATJ"],["上海","ASH"],["重庆","ACQ"],["河北","AHE"],["山西","ASX"],["内蒙古","ANM"],["辽宁","ALN"],["吉林","AJL"],["黑龙江","AHL"],["江苏","AJS"],["浙江","AZJ"],["安徽","AAH"],["福建","AFJ"],["江西","AJX"],["山东","ASD"],["河南","AHA"],["湖北","AHB"],["湖南","AHN"],["广东","AGD"],["广西","AGX"],["海南","AHI"],["四川","ASC"],["贵州","AGZ"],["云南","AYN"],["西藏","AXZ"],["陕西","ASN"],["甘肃","AGS"],["青海","AQH"],["宁夏","ANX"],["新疆","AXJ"],["香港","AXG"],["澳门","AAM"],["台湾","ATW"]]

def station_rows(data):
    if not isinstance(data, list):
        return []
    seen = set()
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        code, city = item.get('code'), item.get('city')
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9]{3,12}', code) or not isinstance(city, str) or not city.strip() or code in seen:
            continue
        seen.add(code)
        rows.append((code, city.strip()[:60]))
    return sorted(rows, key=lambda row: row[1])

def add_nmc_location_rows(group, settings, on_apply):
    province = Adw.ComboRow(title='国内省份 / 直辖市', model=Gtk.StringList.new([p[0] for p in PROVINCES]))
    group.add(province)
    district = Adw.ComboRow(title='城市 / 区县（中央气象台站点）', model=Gtk.StringList.new(['请先加载站点']))
    district.set_enable_search(True)
    district.set_sensitive(False)
    group.add(district)
    action = Adw.ActionRow(title='选择精确气象站点', subtitle='按省加载，选中区县后应用')
    load = Gtk.Button(label='加载区县', valign=Gtk.Align.CENTER)
    apply = Gtk.Button(label='应用站点', valign=Gtk.Align.CENTER, sensitive=False)
    action.add_suffix(load)
    action.add_suffix(apply)
    group.add(action)
    state = {'serial': 0, 'rows': [], 'cache': {}, 'process': None}
    def show(rows, region):
        state['rows'] = rows
        counts = {}
        for code, city in rows:
            counts[city] = counts.get(city, 0) + 1
        district.set_model(Gtk.StringList.new([city if counts[city] == 1 else f'{city}（{code}）' for code, city in rows] or ['暂无站点']))
        current = settings.get_string('island-weather-city')
        index = next((i for i, (code, _) in enumerate(rows) if current == 'nmc:' + code), 0)
        district.set_selected(index)
        district.set_sensitive(bool(rows))
        apply.set_sensitive(bool(rows))
        action.set_subtitle(f'{region} · {len(rows)} 个站点' if rows else '未获取有效站点，请重试')
    def changed(*_args):
        state['serial'] += 1
        if state['process'] is not None:
            try:
                state['process'].force_exit()
            except Exception:
                pass
            state['process'] = None
        state['rows'] = []
        district.set_sensitive(False)
        apply.set_sensitive(False)
        district.set_model(Gtk.StringList.new(['请先加载站点']))
        load.set_sensitive(True)
        action.set_subtitle('按省加载，选中区县后应用')
        idx = province.get_selected()
        if idx < len(PROVINCES) and PROVINCES[idx][1] in state['cache']:
            show(state['cache'][PROVINCES[idx][1]], PROVINCES[idx][0])
    def fetch(*_args):
        idx = province.get_selected()
        if idx >= len(PROVINCES):
            return
        region, code = PROVINCES[idx]
        if code in state['cache']:
            show(state['cache'][code], region)
            return
        changed()
        serial = state['serial']
        load.set_sensitive(False)
        action.set_subtitle('正在加载区县…')
        try:
            proc = Gio.Subprocess.new(['curl','-fsSL','--connect-timeout','4','--max-time','10','--max-filesize','2097152','--user-agent','Mozilla/5.0 LiquidShell/2.2','--','https://www.nmc.cn/rest/province/'+code], Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            state['process'] = proc
        except Exception:
            load.set_sensitive(True)
            action.set_subtitle('无法启动天气请求，请检查 curl')
            return
        def done(source, result):
            if serial != state['serial']:
                return
            state['process'] = None
            load.set_sensitive(True)
            try:
                ok, stdout, _stderr = source.communicate_utf8_finish(result)
                if not ok or not source.get_successful():
                    raise ValueError('request failed')
                rows = station_rows(json.loads(stdout))
                if not rows:
                    raise ValueError('empty station list')
                state['cache'][code] = rows
                show(rows, region)
            except Exception:
                action.set_subtitle('站点加载失败，请检查网络后重试')
        proc.communicate_utf8_async(None, None, done)
    def choose(*_args):
        idx = district.get_selected()
        if idx >= len(state['rows']):
            return
        code, city = state['rows'][idx]
        on_apply('nmc:'+code, city)
        action.set_subtitle('已应用：'+city)
    province.connect('notify::selected', changed)
    load.connect('clicked', fetch)
    apply.connect('clicked', choose)
    return province, district
