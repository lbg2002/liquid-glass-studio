import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {buildWeatherUrl, sanitizeWeatherCity} from '../islandLogic.js';
import {PROPERTIES, ProviderScope, callBus, gioAsync, property, putCard, removeCard,
    safely, watchObjects} from './providerScope.js';

const GSCONNECT = 'org.gnome.Shell.Extensions.GSConnect';
const CALENDAR = 'org.gnome.Shell.CalendarServer';
const CALENDAR_PATH = '/org/gnome/Shell/CalendarServer';
const WEATHER_INTERVAL = 2 * 60 * 60 * 1000;
const TEMP_SUFFIX = /\.(crdownload|part|tmp)$/i;
const IMAGE_SUFFIX = /\.(png|jpe?g|webp)$/i;
const FILE_EVENTS = Gio.FileMonitorEvent;

function readText(path) {
    return safely(() => {
        const [ok, bytes] = GLib.file_get_contents(path);
        return ok ? new TextDecoder().decode(bytes).trim() : null;
    }) ?? null;
}

function readMetric(directory, matches, relativePath, divisor) {
    const dir = safely(() => GLib.Dir.open(directory, 0));
    if (!dir)
        return null;
    let value = null;
    try {
        for (let name = dir.read_name(); name !== null; name = dir.read_name()) {
            if (!matches.test(name))
                continue;
            const text = readText(GLib.build_filenamev([directory, name, relativePath]));
            if (text && Number.isFinite(Number(text)))
                value = Math.max(value ?? -Infinity, Number(text) / divisor);
        }
    } finally {
        dir.close();
    }
    return value;
}

export class WorkflowProvider {
    constructor({onChanged, onToastActivity, onScreenshotCaptured} = {}) {
        this._onChanged = onChanged;
        this._onToastActivity = onToastActivity;
        this._onScreenshotCaptured = onScreenshotCaptured;
        this._features = new Map();
        this._weatherCity = '';
    }

    configure(options = {}) {
        const nextCity = sanitizeWeatherCity(options.weatherCity);
        const cityChanged = nextCity !== this._weatherCity;
        this._weatherCity = nextCity;

        const starters = {
            downloads: scope => this._watchFiles(scope, false),
            screenshots: scope => this._watchFiles(scope, true),
            gsconnect: scope => this._startPhone(scope),
            calendar: scope => this._startCalendar(scope),
            weather: scope => this._startWeather(scope),
            sysmon: () => {},
        };
        for (const [name, start] of Object.entries(starters)) {
            if (!options[name] && this._stop(name)) {
                this._changed();
            } else if (options[name] && !this._features.has(name)) {
                const scope = new ProviderScope();
                scope.cards = new Map();
                this._features.set(name, scope);
                try {
                    start(scope);
                } catch {
                    this._stop(name);
                }
            }
        }
        if (options.weather && cityChanged && this._features.has('weather'))
            this._features.get('weather')?.refetch?.();
    }

    _stop(name) {
        const scope = this._features.get(name);
        if (!scope)
            return false;
        this._features.delete(name);
        scope.destroy();
        scope.cards.clear();
        return true;
    }

    destroy() {
        for (const name of this._features.keys())
            this._stop(name);
    }

    getActivities() {
        return [...this._features.values()].flatMap(scope => [...scope.cards.values()]);
    }

    _changed() {
        this._onChanged?.(this.getActivities());
    }

    _card(scope, card, duration, toast = true) {
        putCard(scope, card, duration, () => this._changed());
        if (toast && scope.active)
            this._onToastActivity?.(card);
    }

    _removeCard(scope, id) {
        removeCard(scope, id, () => this._changed());
    }

    _watchFiles(scope, screenshots) {
        const home = GLib.get_home_dir();
        const path = screenshots
            ? GLib.build_filenamev([GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) ??
                GLib.build_filenamev([home, 'Pictures']), 'Screenshots'])
            : GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD);
        if (!path)
            return;
        const directory = Gio.File.new_for_path(path);
        const tracked = new Map();
        let monitorScope;
        scope.defer(() => monitorScope?.destroy());
        scope.defer(() => tracked.clear());

        const settle = async (file, fullPath, entry) => {
            const attempt = entry.attempt;
            const info = await gioAsync(file, 'query_info_async', 'query_info_finish',
                'standard::type,standard::size,standard::content-type', Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
                GLib.PRIORITY_DEFAULT, scope.cancellable).catch(() => null);
            if (!scope.active || tracked.get(fullPath) !== entry || entry.attempt !== attempt)
                return;
            if (!info || info.get_file_type() !== Gio.FileType.REGULAR) {
                tracked.delete(fullPath);
                this._removeCard(scope, entry.id);
                return;
            }
            if (screenshots && !info.get_size())
                return;
            entry.published = true;
            const shouldToast = !entry.temporary && !entry.toasted;
            if (shouldToast)
                entry.toasted = true;
            const filename = file.get_basename();
            const card = screenshots ? {
                id: entry.id, kind: 'status', sourceLabel: '截图', title: '新截图', subtitle: filename,
                coverPath: fullPath, iconName: 'applets-screenshooter-symbolic',
                actions: [{id: 'copy-shot', label: '复制'}, {id: 'pin-shot', label: '贴图'},
                    {id: 'open-shot-dir', label: '目录'}],
            } : {
                id: entry.id, kind: 'progress', sourceLabel: '下载', title: filename.replace(TEMP_SUFFIX, ''),
                subtitle: entry.temporary ? '下载中...' : '下载完成', sizeBytes: info.get_size(),
                filePath: fullPath, folderPath: path,
                progress: entry.temporary ? undefined : 1,
                coverPath: !entry.temporary && IMAGE_SUFFIX.test(filename) ? fullPath : undefined,
                iconName: entry.temporary ? 'folder-download-symbolic' :
                    Gio.content_type_get_generic_icon_name(info.get_content_type() ?? 'application/octet-stream'),
                actions: [{id: 'open-file', label: '打开'}, {id: 'open-folder', label: '目录'}],
            };
            this._card(scope, card, 0, shouldToast);
            if (screenshots && first && scope.active)
                this._onScreenshotCaptured?.(card);
            if (!entry.temporary) {
                scope.timer(entry.id, 12_000, () => {
                    tracked.delete(fullPath);
                    this._removeCard(scope, entry.id);
                });
            }
        };

        const changed = (file, event) => {
            const fullPath = file?.get_path();
            if (!fullPath || !directory.equal(file.get_parent()))
                return;
            const filename = file.get_basename();
            if (screenshots && !IMAGE_SUFFIX.test(filename))
                return;
            let entry = tracked.get(fullPath);
            const debounce = `settle:${fullPath}`;
            if (event === FILE_EVENTS.DELETED || event === FILE_EVENTS.MOVED_OUT) {
                scope.clearTimer(debounce);
                tracked.delete(fullPath);
                if (entry)
                    this._removeCard(scope, entry.id);
                return;
            }
            if (event === FILE_EVENTS.CREATED || event === FILE_EVENTS.MOVED_IN) {
                entry ??= {id: `${screenshots ? 'shot' : 'dl'}:${fullPath}`, temporary: !screenshots && TEMP_SUFFIX.test(filename)};
                tracked.set(fullPath, entry);
            } else if (![FILE_EVENTS.CHANGED, FILE_EVENTS.CHANGES_DONE_HINT].includes(event)) {
                return;
            }
            if (!entry || (screenshots && entry.published))
                return;
            if (event === FILE_EVENTS.CHANGES_DONE_HINT || event === FILE_EVENTS.MOVED_IN)
                entry.complete = true;
            if (!screenshots && !entry.temporary && !entry.complete)
                return;
            entry.attempt = {};
            scope.timer(debounce, screenshots ? 250 : 300, () => settle(file, fullPath, entry).catch(() => {}));
        };

        const watchDirectory = () => {
            const monitor = safely(() => directory.monitor_directory(Gio.FileMonitorFlags.NONE, scope.cancellable));
            if (!monitor)
                return;
            monitorScope?.destroy();
            monitorScope = new ProviderScope();
            monitorScope.defer(() => monitor.cancel());
            monitorScope.connect(monitor, 'changed', (_monitor, file, other, event) => {
                if (event === FILE_EVENTS.RENAMED || event === FILE_EVENTS.MOVED) {
                    changed(file, FILE_EVENTS.MOVED_OUT);
                    changed(other, FILE_EVENTS.MOVED_IN);
                } else {
                    changed(file, event);
                }
            });
        };

        const parent = directory.get_parent();
        const monitor = safely(() => parent?.monitor_directory(Gio.FileMonitorFlags.NONE, scope.cancellable));
        if (monitor) {
            scope.defer(() => monitor.cancel());
            scope.connect(monitor, 'changed', (_monitor, file, other, event) => {
                if ((file.equal(directory) && [FILE_EVENTS.CREATED, FILE_EVENTS.MOVED_IN].includes(event)) ||
                    other?.equal(directory))
                    watchDirectory();
            });
        }
        watchDirectory();
    }

    _startPhone(scope) {
        const bus = Gio.DBus.session;
        const paths = new Map();
        const actionState = (path, details, state) => {
            const id = `phone:battery:${path}`;
            if (!Array.isArray(state) || !(state[2] >= 0)) {
                this._removeCard(scope, id);
                return;
            }
            this._card(scope, {id, kind: 'status', sourceLabel: 'GSConnect', title: details.name,
                subtitle: `电量 ${state[2]}%`, progress: state[2] / 100,
                iconName: state[1] || 'phone-symbolic'}, 0, false);
        };
        watchObjects(scope, bus, GSCONNECT, '/org/gnome/Shell/Extensions/GSConnect', objects => {
            const connected = new Set();
            for (const object of objects) {
                const device = object.get_interface(`${GSCONNECT}.Device`);
                if (!property(device, 'Connected') || !property(device, 'Paired'))
                    continue;
                const path = object.get_object_path();
                connected.add(path);
                const name = property(device, 'Name') || '手机';
                if (paths.has(path)) {
                    const details = paths.get(path);
                    if (details.name !== name) {
                        details.name = name;
                        actionState(path, details, details.group.get_action_state('battery')?.recursiveUnpack());
                    }
                    continue;
                }
                const group = Gio.DBusActionGroup.get(bus, GSCONNECT, path);
                const deviceScope = new ProviderScope();
                const details = {group, scope: deviceScope, name};
                paths.set(path, details);
                const sync = () => actionState(path, details, group.get_action_state('battery')?.recursiveUnpack());
                deviceScope.connect(group, 'action-added::battery', sync);
                deviceScope.connect(group, 'action-state-changed::battery', sync);
                deviceScope.connect(group, 'action-removed::battery', () => actionState(path, details, null));
                sync();
            }
            for (const [path, details] of paths) {
                if (!connected.has(path)) {
                    details.scope.destroy();
                    paths.delete(path);
                    this._removeCard(scope, `phone:battery:${path}`);
                }
            }
        });
        const sources = new Map();
        const tray = Main.messageTray;
        const watchSource = source => {
            if (sources.has(source) || (source._appId !== GSCONNECT &&
                source.app?.get_id?.() !== `${GSCONNECT}.desktop`))
                return;
            const sourceScope = new ProviderScope();
            sources.set(source, sourceScope);
            sourceScope.connect(source, 'notification-added', (_source, notification) => {
                const iconName = safely(() => notification.gicon?.get_names?.()?.[0]);
                const transfer = ['document-send-symbolic', 'document-save-symbolic'].includes(iconName);
                this._card(scope, {id: `phone:alert:${GLib.uuid_string_random()}`, kind: 'alert',
                    sourceLabel: transfer ? 'GSConnect · 文件传输' : 'GSConnect',
                    title: notification.title || '手机通知', subtitle: notification.body ?? '',
                    iconName: iconName || 'phone-symbolic'}, 12_000);
            });
            sourceScope.connect(source, 'destroy', () => {
                sourceScope.destroy();
                sources.delete(source);
            });
        };
        scope.defer(() => {
            for (const details of paths.values())
                details.scope.destroy();
            for (const sourceScope of sources.values())
                sourceScope.destroy();
            paths.clear();
            sources.clear();
        });
        scope.connect(tray, 'source-added', (_tray, source) => watchSource(source));
        for (const source of tray?.getSources?.() ?? [])
            watchSource(source);
    }

    _startCalendar(scope) {
        const bus = Gio.DBus.session;
        const events = new Map();
        const reminded = new Set();
        scope.defer(() => {
            events.clear();
            reminded.clear();
        });
        const schedule = () => {
            scope.clearTimer('next-meeting');
            const now = Date.now();
            for (const [id, event] of events) {
                if (event.start <= now) {
                    events.delete(id);
                    reminded.delete(event.key);
                }
            }
            const next = [...events.values()].filter(event => event.start > now && !reminded.has(event.key))
                .sort((left, right) => left.start - right.start)[0];
            if (!next)
                return;
            scope.timer('next-meeting', Math.max(1000, next.start - now - 300_000), () => {
                reminded.add(next.key);
                if (next.start > Date.now()) {
                    this._card(scope, {id: `calendar:${next.key}`, kind: 'alert', sourceLabel: '日历',
                        title: next.title, subtitle: '会议即将开始', iconName: 'x-office-calendar-symbolic'}, 12_000);
                }
                if (scope.active)
                    schedule();
            }, true);
        };
        const remove = prefix => {
            for (const id of events.keys()) {
                if (id.startsWith(prefix))
                    events.delete(id);
            }
        };
        scope.subscribe(bus, CALENDAR, CALENDAR, 'EventsAddedOrUpdated', CALENDAR_PATH, null,
            (_bus, _sender, _path, _iface, _signal, params) => {
                const [appointments] = params.recursiveUnpack();
                const recurring = new Set(appointments.filter(([id]) => !id.endsWith('\n'))
                    .map(([id]) => id.slice(0, id.lastIndexOf('\n') + 1)));
                for (const prefix of recurring)
                    remove(prefix);
                for (const [id, title, start] of appointments) {
                    if (start * 1000 > Date.now())
                        events.set(id, {key: `${id}:${start}`, title: title || '会议', start: start * 1000});
                    else
                        events.delete(id);
                }
                schedule();
            });
        scope.subscribe(bus, CALENDAR, CALENDAR, 'EventsRemoved', CALENDAR_PATH, null,
            (_bus, _sender, _path, _iface, _signal, params) => {
                for (const id of params.recursiveUnpack()[0])
                    remove(id);
                schedule();
            });
        scope.subscribe(bus, CALENDAR, CALENDAR, 'ClientDisappeared', CALENDAR_PATH, null,
            (_bus, _sender, _path, _iface, _signal, params) => {
                remove(`${params.recursiveUnpack()[0]}\n`);
                schedule();
            });
        const watch = Gio.bus_watch_name_on_connection(bus, CALENDAR, Gio.BusNameWatcherFlags.AUTO_START,
            async (_bus, _name, owner) => {
                try {
                    const [range] = await callBus(bus, owner, CALENDAR_PATH, PROPERTIES, 'GetAll',
                        new GLib.Variant('(s)', [CALENDAR]), scope);
                    if (!scope.active)
                        return;
                    const now = Math.floor(Date.now() / 1000);
                    const since = range.Until > range.Since ? range.Since : now;
                    const until = range.Until > range.Since ? range.Until : now + 7 * 86400;
                    await callBus(bus, owner, CALENDAR_PATH, CALENDAR, 'SetTimeRange',
                        new GLib.Variant('(xxb)', [since, until, true]), scope);
                } catch {
                    if (scope.active)
                        schedule();
                }
            }, () => {
                events.clear();
                scope.clearTimer('next-meeting');
            });
        scope.defer(() => Gio.bus_unwatch_name(watch));
    }

    _weatherIconFor(description, code, precipitation) {
        const desc = String(description || '');
        const c = Number(code) || 0;
        if (/thunder|storm|雷/i.test(desc) || [200, 386, 389, 392, 395].includes(c))
            return 'weather-storm-symbolic';
        if (/snow|sleet|blizzard|雪/i.test(desc) || (c >= 323 && c <= 338) || (c >= 368 && c <= 377))
            return 'weather-snow-symbolic';
        if (precipitation || /rain|drizzle|shower|雨/i.test(desc))
            return 'weather-showers-symbolic';
        if (/fog|mist|haze|雾|霾/i.test(desc) || [143, 248, 260].includes(c))
            return 'weather-fog-symbolic';
        if (/overcast|阴/i.test(desc) || c === 122)
            return 'weather-overcast-symbolic';
        if (/cloud|partly|多云/i.test(desc) || [116, 119].includes(c))
            return 'weather-few-clouds-symbolic';
        return 'weather-clear-symbolic';
    }

    _startWeather(scope) {
        const monitor = Gio.NetworkMonitor.get_default();
        let online = monitor.get_network_available();
        let process = null;
        let lastAttempt = null;
        scope.defer(() => {
            if (process)
                process.force_exit();
        });
        const fetch = async () => {
            if (!scope.active || process || !online)
                return;
            lastAttempt = GLib.get_monotonic_time();
            const url = buildWeatherUrl(this._weatherCity);
            const activeProcess = Gio.Subprocess.new(
                ['curl', '-fsSL', '--max-time', '8', '--', url],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE,
            );
            process = activeProcess;
            try {
                const [, stdout] = await gioAsync(activeProcess, 'communicate_utf8_async', 'communicate_utf8_finish',
                    null, scope.cancellable);
                if (!scope.active || !activeProcess.get_successful())
                    return;
                const data = JSON.parse(stdout);
                const current = data.current_condition?.[0];
                if (!current)
                    return;
                const enDesc = current.weatherDesc?.[0]?.value ?? '';
                const zhDesc = current.lang_zh?.[0]?.value ?? '';
                const description = zhDesc || enDesc;
                const precipitation = Number(current.precipMM) > 0 || /rain|drizzle|snow|sleet/i.test(enDesc);
                const alert = Array.isArray(data.weatherAlert) && data.weatherAlert.length > 0;
                const detectedCity = data.nearest_area?.[0]?.areaName?.[0]?.value ?? '';
                const city = this._weatherCity || detectedCity || '自动定位';
                const iconName = this._weatherIconFor(`${enDesc} ${description}`, current.weatherCode, precipitation);
                const today = data.weather?.[0];
                scope.summary = {
                    city,
                    queryCity: this._weatherCity,
                    temperatureC: Number(current.temp_C),
                    feelsLikeC: Number(current.FeelsLikeC),
                    humidity: Number(current.humidity),
                    minTempC: today?.mintempC !== undefined ? Number(today.mintempC) : null,
                    maxTempC: today?.maxtempC !== undefined ? Number(today.maxtempC) : null,
                    description,
                    iconName,
                    precipitation,
                    alert,
                    updatedAtMs: Date.now(),
                };
                if (precipitation || alert) {
                    this._card(scope, {id: 'weather:alert', kind: 'alert', sourceLabel: '天气',
                        title: alert ? '天气预警' : '当前有降水',
                        subtitle: `${city} · ${current.temp_C}°C · ${description}`,
                        iconName}, 12_000);
                } else {
                    this._removeCard(scope, 'weather:alert');
                }
                this._changed();
            } catch {
                return;
            } finally {
                if (process === activeProcess)
                    process = null;
            }
        };
        scope.refetch = () => {
            if (process) {
                try {
                    process.force_exit();
                } catch {
                    // ignore
                }
                process = null;
            }
            lastAttempt = null;
            fetch();
        };
        scope.connect(monitor, 'network-changed', (_monitor, available) => {
            const restored = available && !online;
            online = available;
            if (restored && (lastAttempt === null ||
                (GLib.get_monotonic_time() - lastAttempt) / 1000 >= WEATHER_INTERVAL))
                fetch();
        });
        fetch();
        scope.timer('weather-refresh', WEATHER_INTERVAL, () => {
            if (lastAttempt === null || (GLib.get_monotonic_time() - lastAttempt) / 1000 >= WEATHER_INTERVAL)
                fetch();
        }, true);
    }

    refreshWeather() {
        this._features.get('weather')?.refetch?.();
    }

    getWeatherSummary() {
        const summary = this._features.get('weather')?.summary;
        return summary ? {...summary} : null;
    }

    readSysmonSnapshot() {
        const scope = this._features.get('sysmon');
        if (!scope)
            return null;
        const timestamp = GLib.get_monotonic_time();
        const cpu = readText('/proc/stat')?.match(/^cpu\s+([0-9\s]+)$/m)?.[1].trim().split(/\s+/).slice(0, 8).map(Number);
        const total = cpu?.reduce((sum, value) => sum + value, 0) ?? null;
        const idle = cpu ? cpu[3] + (cpu[4] ?? 0) : null;
        const memory = new Map([...((readText('/proc/meminfo') ?? '').matchAll(/^(\w+):\s+(\d+) kB$/gm))]
            .map(([, key, value]) => [key, Number(value)]));
        const interfaces = new Map();
        for (const line of (readText('/proc/net/dev') ?? '').split('\n').slice(2)) {
            const [name, stats] = line.split(':');
            if (!stats || name.trim() === 'lo')
                continue;
            const fields = stats.trim().split(/\s+/).map(Number);
            if (fields.length >= 9)
                interfaces.set(name.trim(), [fields[0], fields[8]]);
        }
        const previous = scope.snapshot;
        const elapsed = previous ? (timestamp - previous.timestamp) / 1_000_000 : 0;
        const cpuDelta = total !== null && previous?.total != null ? total - previous.total : 0;
        const rates = [0, 0];
        if (elapsed > 0) {
            for (const [name, counters] of interfaces) {
                const before = previous.interfaces.get(name);
                if (before)
                    counters.forEach((bytes, index) => rates[index] += Math.max(0, bytes - before[index]));
            }
        }
        scope.snapshot = {timestamp, total, idle, interfaces};
        const memoryTotalKiB = memory.get('MemTotal') ?? null;
        const memoryAvailableKiB = memory.get('MemAvailable') ?? null;
        return {
            cpuPercent: cpuDelta > 0 ? Math.max(0, Math.min(100, 100 * (1 - (idle - previous.idle) / cpuDelta))) : null,
            memoryTotalKiB, memoryAvailableKiB,
            memoryUsedKiB: memoryTotalKiB !== null && memoryAvailableKiB !== null ? memoryTotalKiB - memoryAvailableKiB : null,
            temperatureC: readMetric('/sys/class/thermal', /^thermal_zone\d+$/, 'temp', 1000),
            rxKBps: elapsed > 0 ? rates[0] / elapsed / 1024 : null,
            txKBps: elapsed > 0 ? rates[1] / elapsed / 1024 : null,
            batteryPowerW: readMetric('/sys/class/power_supply', /^BAT[\w-]*$/, 'power_now', 1_000_000),
        };
    }
}
