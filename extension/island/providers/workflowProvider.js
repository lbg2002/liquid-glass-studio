import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {buildWeatherUrl, sanitizeWeatherCity} from '../islandLogic.js';
import {downloadSnapshot} from '../downloadModel.js';
import {FileWorkQueue} from '../bridge/fileWorkQueue.js';
import {observeSystemTasks} from '../bridge/systemTasks.js';
import {normalizeSources} from '../bridge/calendar.js';
import {observeSharedCalendar} from '../bridge/calendarObserver.js';
import {nmcQuery, selectNmcStation, normalizeNmc, normalizeMeteo, solarPhase, nmcForecastPage, parseNmcHourlyPage, retainNmcHourly, normalizeNmcAir, isDeviceLocationQuery, parseStaticGeolocation, parseReverseGeocode} from '../weatherModel.js';
import {PROPERTIES, ProviderScope, callBus, gioAsync, property, putCard, removeCard,
    safely, watchObjects} from './providerScope.js';

const GSCONNECT = 'org.gnome.Shell.Extensions.GSConnect';
const CALENDAR = 'org.gnome.Shell.CalendarServer';
const CALENDAR_PATH = '/org/gnome/Shell/CalendarServer';
const WEATHER_RETRY_MS = 60 * 1000;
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
        this._weatherSource = 'auto';
        this._weatherIntervalMs = 15 * 60 * 1000;
        this._weatherAlerts = true;
    }

    configure(options = {}) {
        const existingWeather = this._features.get('weather');
        const nextCity = sanitizeWeatherCity(options.weatherCity);
        const nextSource = ['auto', 'nmc', 'open-meteo', 'wttr'].includes(options.weatherSource) ? options.weatherSource : 'auto';
        const nextInterval = Math.max(5, Math.min(120, Number(options.weatherIntervalMin) || 15)) * 60 * 1000;
        const nextAlerts = options.weatherAlerts !== false;
        const cityChanged = nextCity !== this._weatherCity || nextSource !== this._weatherSource;
        const intervalChanged = nextInterval !== this._weatherIntervalMs;
        this._weatherCity = nextCity;
        this._weatherSource = nextSource;
        this._weatherIntervalMs = nextInterval;
        this._weatherAlerts = nextAlerts;

        this.setDownloadEvidence(options.downloadEvidence);
        const shared=options.calendarShared===true;
        const sources=normalizeSources(options.calendarSources);
        const sourceKey=JSON.stringify(sources);
        const existingCalendar=this._features.get('calendar');
        if(existingCalendar&&(existingCalendar.shared!==shared||(shared&&existingCalendar.sourceKey!==sourceKey))){this._stop('calendar');this._changed();}
        const starters = {
            downloads: scope => this._watchFiles(scope, false),
            screenshots: scope => this._watchFiles(scope, true),
            gsconnect: scope => this._startPhone(scope),
            calendar: scope => {scope.shared=shared;scope.sourceKey=sourceKey;if(shared)this._startSharedCalendar(scope,sources);else this._startCalendar(scope);},
            weather: scope => this._startWeather(scope),
            systemTasks: scope => this._startSystemTasks(scope,options.systemTaskInterval??2000),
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
        this._features.get('systemTasks')?.setSystemTaskInterval?.(options.systemTaskInterval??2000);
        if (options.weather && existingWeather) {
            if (cityChanged) existingWeather.refetch?.(true);
            else if (intervalChanged) existingWeather.reschedule?.();
            if (!nextAlerts) this._removeCard(existingWeather, 'weather:alert');
        }
    }

    setSystemTaskPrivacy(sharing){
        this._systemTaskSharing=Boolean(sharing);
        this._features.get('systemTasks')?.syncSystemTaskPrivacy?.();
    }

    _startSystemTasks(scope,initialInterval){
        let inner=null,sleeping=false,interval=initialInterval;
        const stop=()=>{
            if(inner){const old=inner;inner=null;old.destroy();}
            for(const id of [...scope.cards.keys()])this._removeCard(scope,id);
        };
        const sync=()=>{
            if(!scope.active||sleeping||this._systemTaskSharing||Main.sessionMode?.isLocked||Main.sessionMode?.isGreeter){stop();return;}
            if(inner)return;
            inner=new ProviderScope();
            try{
                observeSystemTasks(inner,{put:(card,ttl,toast)=>this._card(scope,card,ttl,toast),
                    remove:id=>this._removeCard(scope,id)},undefined,undefined,interval);
            }catch{stop();}
        };
        scope.syncSystemTaskPrivacy=sync;
        scope.setSystemTaskInterval=ms=>{interval=ms;inner?.setSystemTaskInterval?.(ms);};
        scope.connect(Main.sessionMode,'updated',sync);
        try{
            scope.subscribe(Gio.DBus.system,'org.freedesktop.login1','org.freedesktop.login1.Manager',
                'PrepareForSleep','/org/freedesktop/login1',null,
                (_b,_s,_p,_i,_sig,params)=>{sleeping=Boolean(params.deepUnpack()[0]);sync();});
        }catch{}
        scope.defer(()=>{delete scope.syncSystemTaskPrivacy;delete scope.setSystemTaskInterval;stop();});
        sync();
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

    setDownloadEvidence(sessionKey){
        // A change of actual authenticated match sessions starts a new evidence
        // generation; visibility by itself is not permission to retain paths.
        const key=typeof sessionKey==='string'&&sessionKey?sessionKey:false;
        if(this._downloadEvidenceKey===key)return;
        this._downloadEvidenceKey=key;this._downloadEvidenceEnabled=Boolean(key);
        const scope=this._features.get('downloads');
        if(scope){scope.evidence?.clear();scope.evidence=key?new Map():null;}
    }

    // Private existing observer evidence, not included in public activity data.
    downloadEvidence(){
        const scope=this._features.get('downloads');
        if(!scope?.evidence||scope.cards.size>64||scope.evidence.size!==scope.cards.size)return [];
        return [...scope.evidence.values()].filter(e=>scope.cards.has(e.id));
    }

    _changed() {
        this._onChanged?.();
    }

    _card(scope, card, duration, toast = true) {
        putCard(scope, card, duration, () => this._changed());
        if (toast && scope.active)
            this._onToastActivity?.(card);
    }

    _removeCard(scope, id) {
        scope.evidence?.delete(id);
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
        const clock=()=>GLib.get_monotonic_time()/1000;
        const queue=new FileWorkQueue({clock,
            schedule:(ms,cb)=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{cb();return GLib.SOURCE_REMOVE;}),
            cancel:id=>GLib.Source.remove(id),run:(p,e,j)=>settle(Gio.File.new_for_path(p),p,e,j),
            removed:e=>{if(scope.active)this._removeCard(scope,e.id);}});
        const tracked=queue.entries;
        if(!screenshots&&this._downloadEvidenceEnabled)scope.evidence=new Map();
        let monitorScope;
        scope.defer(() => monitorScope?.destroy());
        scope.defer(() => {queue.destroy();scope.evidence?.clear();});

        const settle = async (file, fullPath, entry, job) => {
            const cancellable=new Gio.Cancellable();job.abort=()=>cancellable.cancel();
            const info = await gioAsync(file, 'query_info_async', 'query_info_finish',
                'standard::type,standard::size,standard::content-type', Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,
                GLib.PRIORITY_DEFAULT, cancellable).catch(() => null);
            if (!scope.active || !queue.current(fullPath,entry,job))
                return;
            if (!info || info.get_file_type() !== Gio.FileType.REGULAR) {
                queue.remove(fullPath);
                return;
            }
            if (screenshots && !info.get_size())
                return;
            const first = !entry.published;
            entry.published = true;
            const shouldToast = entry.temporary ? first : !entry.toasted;
            if (!entry.temporary && shouldToast)
                entry.toasted = true;
            const filename = file.get_basename();
            const download = screenshots ? null : downloadSnapshot(filename, info.get_size(),
                entry.temporary, entry.sample, GLib.get_monotonic_time()/1000);
            if(download) entry.sample=download.sample;
            const card = screenshots ? {
                id: entry.id, kind: 'status', sourceLabel: '截图', title: '新截图', subtitle: filename,
                coverPath: fullPath, iconName: 'applets-screenshooter-symbolic',
                actions: [{id: 'copy-shot', label: '复制'}, {id: 'pin-shot', label: '贴图'},
                    {id: 'open-shot-dir', label: '目录'}],
            } : {
                id: entry.id, kind: 'progress', sourceLabel: '下载', title: download.title,
                subtitle: download.subtitle, sizeBytes: download.sizeBytes,
                filePath: entry.temporary ? undefined : fullPath, folderPath: path,
                progress: download.progress,
                coverPath: !entry.temporary && IMAGE_SUFFIX.test(filename) ? fullPath : undefined,
                iconName: entry.temporary ? 'folder-download-symbolic' :
                    Gio.content_type_get_generic_icon_name(info.get_content_type() ?? 'application/octet-stream'),
                actions: entry.temporary ? [{id: 'open-folder', label: '目录'}] :
                    [{id: 'open-file', label: '打开'}, {id: 'open-folder', label: '目录'}],
            };
            if(!screenshots&&scope.evidence){
                // Only actual regular-file observation, including actual rename target.
                if(scope.evidence.size<65||scope.evidence.has(entry.id))scope.evidence.set(entry.id,{id:entry.id,root:path,path:fullPath,at:GLib.get_monotonic_time()/1000});
            }
            this._card(scope, card, 0, shouldToast);
            if (screenshots && first && scope.active)
                this._onScreenshotCaptured?.(card);
            if (!entry.temporary)queue.touch(fullPath,null,12000);
        };

        const changed = (file, event) => {
            const fullPath = file?.get_path();
            if (!fullPath || !directory.equal(file.get_parent()))
                return;
            const filename = file.get_basename();
            if (screenshots && !IMAGE_SUFFIX.test(filename))
                return;
            let entry = tracked.get(fullPath);
            if (event === FILE_EVENTS.DELETED || event === FILE_EVENTS.MOVED_OUT) {
                queue.remove(fullPath);
                return;
            }
            if (event === FILE_EVENTS.CREATED || event === FILE_EVENTS.MOVED_IN ||
                (!screenshots && TEMP_SUFFIX.test(filename) && [FILE_EVENTS.CHANGED,FILE_EVENTS.CHANGES_DONE_HINT].includes(event))) {
                if(!entry){
                    entry={id: `${screenshots ? 'shot' : 'dl'}:${fullPath}`, temporary: !screenshots && TEMP_SUFFIX.test(filename)};
                    if(!queue.add(fullPath,entry))return;
                }
            } else if (![FILE_EVENTS.CHANGED, FILE_EVENTS.CHANGES_DONE_HINT].includes(event)) {
                return;
            }
            if (!entry || (screenshots && entry.published))
                return;
            if (event === FILE_EVENTS.CHANGES_DONE_HINT || event === FILE_EVENTS.MOVED_IN)
                entry.complete = true;
            if (!screenshots && !entry.temporary && !entry.complete){queue.touch(fullPath,null,60000);return;}
            // One deadline per directory, eight in-flight queries, latest dirty event.
            queue.touch(fullPath,screenshots?250:500,entry.temporary?300000:60000);
        };

        const watchDirectory = () => {
            monitorScope?.destroy();monitorScope=null;queue.clear();
            const monitor = safely(() => directory.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, scope.cancellable));
            if (!monitor)
                return;
            monitorScope = new ProviderScope();
            monitorScope.defer(() => monitor.cancel());
            monitorScope.connect(monitor, 'changed', (_monitor, file, other, event) => {
                if (event === FILE_EVENTS.RENAMED || event === FILE_EVENTS.MOVED) {
                    const oldPath=file?.get_path(),newPath=other?.get_path();
                    const entry=tracked.get(oldPath);
                    if(!screenshots&&entry?.temporary&&newPath&&oldPath!==newPath&&
                        directory.equal(other.get_parent())) {
                        // Preserve the activity across the browser's final rename.
                        queue.move(oldPath,newPath);
                        entry.temporary=TEMP_SUFFIX.test(other.get_basename());
                        changed(other,FILE_EVENTS.MOVED_IN);
                    } else {
                        changed(file, FILE_EVENTS.MOVED_OUT);
                        changed(other, FILE_EVENTS.MOVED_IN);
                    }
                } else {
                    changed(file, event);
                }
            });
        };

        const parent = directory.get_parent();
        const monitor = safely(() => parent?.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, scope.cancellable));
        if (monitor) {
            scope.defer(() => monitor.cancel());
            scope.connect(monitor, 'changed', (_monitor, file, other, event) => {
                if(file?.equal(directory)&&[FILE_EVENTS.DELETED,FILE_EVENTS.MOVED_OUT,FILE_EVENTS.RENAMED,FILE_EVENTS.MOVED].includes(event)){
                    monitorScope?.destroy();monitorScope=null;queue.clear();
                }
                if ((file?.equal(directory) && [FILE_EVENTS.CREATED, FILE_EVENTS.MOVED_IN].includes(event)) ||
                    other?.equal(directory))watchDirectory();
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

    _startSharedCalendar(scope,sources) {
        observeSharedCalendar(scope,sources,{
            put:(card,remind)=>this._card(scope,card,0,remind),
            remove:()=>this._removeCard(scope,'calendar:shared'),
            remind:card=>this._onToastActivity?.(card),
        });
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
        let running = false;
        let generation = 0;
        let retryDelay = WEATHER_RETRY_MS;
        let cachedLocation = null;
        let cachedStation = null;
        let cachedStationKey = '';
        let lastSolarPhase = '';
        let lastAlertKey = '';
        scope.defer(() => {
            if (process)
                safely(() => process.force_exit());
        });

        const request = async (url, token, asText=false) => {
            if (!scope.active || token !== generation)
                throw new Error('stale weather request');
            const child = Gio.Subprocess.new(
                ['curl', '-fsSL', '--connect-timeout', '4', '--max-time', '8', '--max-filesize', '2097152', '--user-agent', 'Mozilla/5.0 (X11; Linux x86_64) LiquidShell/2.2', '--', url],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            process = child;
            try {
                const [, stdout] = await gioAsync(child, 'communicate_utf8_async', 'communicate_utf8_finish',
                    null, scope.cancellable);
                if (!scope.active || token !== generation || !child.get_successful())
                    throw new Error('weather request failed');
                return asText?stdout:JSON.parse(stdout);
            } finally {
                if (process === child)
                    process = null;
            }
        };
        const coords = (latitude, longitude, city) => {
            if (latitude === null || longitude === null || latitude === undefined || longitude === undefined ||
                String(latitude).trim() === '' || String(longitude).trim() === '')
                return null;
            const lat = Number(latitude), lon = Number(longitude);
            return Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180
                ? {lat, lon, city} : null;
        };
        const number = value => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value))
            ? Number(value) : null;
        const wttr = async (city, token) => {
            const data = await request(buildWeatherUrl(city), token);
            const current = data.current_condition?.[0];
            if (!current || number(current.temp_C) === null)
                throw new Error('invalid wttr weather');
            const enDesc = current.weatherDesc?.[0]?.value ?? '';
            const description = current.lang_zh?.[0]?.value || enDesc;
            const precipitation = Number(current.precipMM) > 0 || /rain|drizzle|snow|sleet/i.test(enDesc);
            const alert = Array.isArray(data.weatherAlert) && data.weatherAlert.length > 0;
            const area = data.nearest_area?.[0];
            const detected = area?.areaName?.[0]?.value || '自动定位';
            cachedLocation = coords(area?.latitude, area?.longitude, city || detected);
            const today = data.weather?.[0];
            return {city: city || detected, queryCity: city, source: 'wttr.in',
                temperatureC: number(current.temp_C), feelsLikeC: number(current.FeelsLikeC),
                humidity: number(current.humidity), minTempC: number(today?.mintempC),
                maxTempC: number(today?.maxtempC), description,
                iconName: this._weatherIconFor(enDesc + ' ' + description, current.weatherCode, precipitation),
                precipitation, alert, updatedAtMs: Date.now()};
        };
        const resolveLocation = async (city,token) => {
            if (cachedLocation) return cachedLocation;
            const pair = city.match(/^([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)$/);
            if(pair) return cachedLocation=coords(pair[1],pair[2],city);
            if(!city || /^https:|^nmc:|^auto:/i.test(city))return null;
            const requested=nmcQuery(city);
            const name=requested?.name||city.split(/[\s,，/]+/).filter(Boolean).pop();
            const data=await request('https://geocoding-api.open-meteo.com/v1/search?count=10&language=zh&name='+encodeURIComponent(name),token);
            const candidates=(data.results||[]).filter(r=>r.name);
            const region=nmcQuery(city);
            const norm=s=>String(s||'').replace(/(?:省|市|区|县)$/,'');
            const chosen=region?candidates.find(r=>r.country_code==='CN'&&norm(r.name)===region.name&&nmcQuery(r.admin1||'')?.province===region.province):candidates[0];
            if(!chosen)return null;
            const loc=coords(chosen.latitude,chosen.longitude,chosen.name);
            return cachedLocation=loc?{...loc,country:chosen.country_code,admin:chosen.admin1}:null;
        };
        const readLocationProps = async locPath => {
            const props = await callBus(Gio.DBus.system, 'org.freedesktop.GeoClue2', locPath,
                PROPERTIES, 'GetAll', new GLib.Variant('(s)', ['org.freedesktop.GeoClue2.Location']),
                scope, Gio.DBusCallFlags.NONE);
            const map = props?.[0] || {};
            const lat = Number(map.Latitude);
            const lon = Number(map.Longitude);
            const desc = typeof map.Description === 'string' ? map.Description.trim() : '';
            return Number.isFinite(lat) && Number.isFinite(lon) ? {lat, lon, desc} : null;
        };
        const locateViaGeoClue = async token => {
            if (!scope.active || token !== generation)
                return null;
            let clientPath = null;
            let subId = 0;
            let timeoutId = 0;
            try {
                const res = await callBus(Gio.DBus.system, 'org.freedesktop.GeoClue2',
                    '/org/freedesktop/GeoClue2/Manager', 'org.freedesktop.GeoClue2.Manager',
                    'GetClient', null, scope, Gio.DBusCallFlags.NONE);
                clientPath = res?.[0];
                if (!clientPath || !scope.active || token !== generation)
                    return null;
                await callBus(Gio.DBus.system, 'org.freedesktop.GeoClue2', clientPath,
                    PROPERTIES, 'Set',
                    new GLib.Variant('(ssv)', ['org.freedesktop.GeoClue2.Client', 'DesktopId', new GLib.Variant('s', 'org.gnome.Shell')]),
                    scope, Gio.DBusCallFlags.NONE);
                await callBus(Gio.DBus.system, 'org.freedesktop.GeoClue2', clientPath,
                    PROPERTIES, 'Set',
                    new GLib.Variant('(ssv)', ['org.freedesktop.GeoClue2.Client', 'RequestedAccuracyLevel', new GLib.Variant('u', 6)]),
                    scope, Gio.DBusCallFlags.NONE);
                const locPath = await new Promise(resolve => {
                    let done = false;
                    const finish = p => {
                        if (done) return;
                        done = true;
                        if (timeoutId) { GLib.Source.remove(timeoutId); timeoutId = 0; }
                        if (subId) { safely(() => Gio.DBus.system.signal_unsubscribe(subId)); subId = 0; }
                        resolve(p || null);
                    };
                    subId = Gio.DBus.system.signal_subscribe('org.freedesktop.GeoClue2',
                        'org.freedesktop.GeoClue2.Client', 'LocationUpdated', clientPath, null,
                        Gio.DBusSignalFlags.NONE, (_b, _s, _p, _i, _sig, params) => {
                            const unpacked = safely(() => params.deepUnpack()) || [];
                            finish(unpacked[1]);
                        });
                    timeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 7000, () => {
                        timeoutId = 0;
                        finish(null);
                        return GLib.SOURCE_REMOVE;
                    });
                    callBus(Gio.DBus.system, 'org.freedesktop.GeoClue2', clientPath,
                        'org.freedesktop.GeoClue2.Client', 'Start', null, scope, Gio.DBusCallFlags.NONE)
                        .then(async () => {
                            if (done || !scope.active || token !== generation) return;
                            const existing = await callBus(Gio.DBus.system, 'org.freedesktop.GeoClue2', clientPath,
                                PROPERTIES, 'Get', new GLib.Variant('(ss)', ['org.freedesktop.GeoClue2.Client', 'Location']),
                                scope, Gio.DBusCallFlags.NONE).catch(() => null);
                            const p = existing?.[0];
                            if (p && p !== '/')
                                finish(p);
                        })
                        .catch(() => finish(null));
                });
                if (!locPath || !scope.active || token !== generation)
                    return null;
                return await readLocationProps(locPath);
            } catch {
                return null;
            } finally {
                if (timeoutId) GLib.Source.remove(timeoutId);
                if (subId) safely(() => Gio.DBus.system.signal_unsubscribe(subId));
                if (clientPath) {
                    safely(() => Gio.DBus.system.call('org.freedesktop.GeoClue2', clientPath,
                        'org.freedesktop.GeoClue2.Client', 'Stop', null, null,
                        Gio.DBusCallFlags.NO_AUTO_START, 1000, null, null));
                }
            }
        };
        const locateDevice = async token => {
            if (cachedLocation?.fromDevice)
                return cachedLocation;
            let rawLoc = await locateViaGeoClue(token);
            if (!rawLoc)
                rawLoc = parseStaticGeolocation(readText('/etc/geolocation') || '');
            if (!rawLoc || !scope.active || token !== generation)
                return null;
            let resolved = null;
            try {
                const geoJson = await request(
                    `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${encodeURIComponent(rawLoc.lat)}&lon=${encodeURIComponent(rawLoc.lon)}&zoom=10&accept-language=zh-CN`,
                    token);
                resolved = parseReverseGeocode(geoJson, rawLoc.lat, rawLoc.lon);
            } catch {
                resolved = null;
            }
            const loc = resolved || {
                lat: rawLoc.lat,
                lon: rawLoc.lon,
                city: rawLoc.desc || `${rawLoc.lat.toFixed(2)},${rawLoc.lon.toFixed(2)}`,
                municipality: rawLoc.desc || '',
                district: rawLoc.desc || '',
                province: '',
                country: '',
                admin: '',
            };
            loc.fromDevice = true;
            cachedLocation = loc;
            return loc;
        };
        const meteo = async (city, token, location=null) => {
            const loc=location||await resolveLocation(city,token);
            if(!loc)throw new Error('Open-Meteo requires verified location');
            const data=await request('https://api.open-meteo.com/v1/forecast?latitude='+loc.lat+'&longitude='+loc.lon+
                '&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,precipitation,is_day,wind_speed_10m,wind_direction_10m'+
                '&daily=temperature_2m_max,temperature_2m_min,weather_code,sunrise,sunset,wind_direction_10m_dominant'+
                '&minutely_15=precipitation&forecast_minutely_15=12&hourly=temperature_2m,weather_code,precipitation,precipitation_probability,uv_index,relative_humidity_2m,wind_speed_10m,wind_direction_10m&wind_speed_unit=ms&timezone=auto&forecast_days=7',token);
            const summary=normalizeMeteo(data,loc,city);
            if(!summary)throw new Error('invalid Open-Meteo weather');
            return summary;
        };
        const nmc = async (city,token) => {
            let q=nmcQuery(city);
            if(!q && city && !/^https:|^nmc:/.test(city)) {
                const loc=await resolveLocation(city,token);
                if(loc?.country==='CN')q=nmcQuery(loc.city,loc.admin);
            }
            if(!q)throw new Error('NMC location requires province/district or station URL');
            const stationKey=JSON.stringify(q);
            if(!cachedStation || cachedStationKey!==stationKey) {
                cachedStation=q.code?{code:q.code}:selectNmcStation(await request('https://www.nmc.cn/rest/province/'+q.province,token),q);
                cachedStationKey=stationKey;
            }
            if(!cachedStation)throw new Error('NMC district not uniquely matched');
            const summary=normalizeNmc(await request('https://www.nmc.cn/rest/weather?stationid='+encodeURIComponent(cachedStation.code),token),city);
            if(!summary)throw new Error('invalid NMC weather');
            const returned=summary.stationCity;
            const stationId=summary.stationCode;
            if((cachedStation.city && returned!==cachedStation.city) || (stationId && stationId!==cachedStation.code))
                throw new Error('NMC station mismatch');
            // Use the same station's own published future table first.
            // The JSON passedchart is observation history and is never a forecast.
            const page=summary.stationPage||nmcForecastPage(cachedStation.url);
            summary.hourlyDiagnostic=page?'NMC_PAGE_NO_FUTURE_SLOTS':'NMC_PAGE_MISSING';
            // Keep the previous complete same-station snapshot while refreshing
            // (including hourly and temperature history); never flash empty tabs.
            if (scope.active && token === generation && (!scope.summary ||
                scope.summary.stationCode!==summary.stationCode || scope.summary.queryCity!==city)) {
                scope.summary = {...summary};
                this._changed();
            }
            if(page){
                try{
                    summary.hourly=parseNmcHourlyPage(await request(page,token,true),Date.now(),summary.stationCity);
                    if(summary.hourly.length){summary.hourlySource='中央气象台 · 3小时';summary.hourlyDiagnostic='NMC_OK';}
                }catch(error){summary.hourlyDiagnostic='NMC_PAGE_FETCH_FAILED';}
            }
            if(summary.aqi===null){
                try{
                    const air=normalizeNmcAir(await request('https://www.nmc.cn/f/rest/aqi/'+encodeURIComponent(cachedStation.code),token));
                    if(air)Object.assign(summary,air);
                }catch(error){ /* AQI may be missing at district stations. */ }
            }
            // Supplement hourly forecasts even in explicit NMC mode, but only
            // for a uniquely matched district and always label the model source.
            if(!summary.hourly.length){
                try{
                    const loc=await resolveLocation(summary.province+' '+summary.stationCity,token);
                    const norm=s=>String(s||'').trim().replace(/(?:省|市|区|县| District)$/i,'');
                    if(loc?.country==='CN'&&norm(loc.city)===norm(summary.stationCity)&&nmcQuery(loc.admin||'')?.province===nmcQuery(summary.province)?.province){
                        const extra=await meteo(city,token,loc);
                        summary.hourly=extra.hourly;
                        summary.showers=extra.showers;
                        if(summary.hourly.length){summary.hourlySource='Open-Meteo';summary.hourlyDiagnostic='OPEN_METEO_FALLBACK';}
                        if(!summary.description&&extra.description){
                            summary.description=extra.description;
                            summary.iconName=extra.iconName;
                            summary.conditionSource='Open-Meteo 模式估计';
                        }
                    }
                }catch(error){ /* Keep valid current and daily data. */ }
            }
            if(summary.hourly.length)summary.hourlyFetchedAtMs=Date.now();
            else retainNmcHourly(summary,scope.summary);
            if(!summary.hourly.length)summary.hourlyUnavailable='当前站点分时数据暂不可用；可刷新重试，七天预报仍正常。';
            return summary;
        };
        const schedule = delay => scope.timer('weather-refresh', delay, () => fetchWeather(), true);
        const fetchWeather = async () => {
            if (!scope.active || running || !online)
                return;
            scope.clearTimer('weather-refresh');
            running = true;
            const token = generation;
            const city = this._weatherCity;
            let ok = false;
            try {
                scope.locationError = '';
                let summary;
                const wantDevice = isDeviceLocationQuery(city);
                const wantIpOnly = city.toLowerCase() === 'auto:ip';
                const resolveDeviceWeather = async () => {
                    const loc = await locateDevice(token);
                    if (!loc)
                        return null;
                    let s = null;
                    if (loc.country === 'CN' && this._weatherSource !== 'open-meteo' && this._weatherSource !== 'wttr') {
                        const candidates = [
                            [loc.province, loc.district].filter(Boolean).join(' '),
                            [loc.province, loc.municipality].filter(Boolean).join(' '),
                        ].filter(Boolean);
                        for (const candidate of candidates) {
                            try {
                                s = await nmc(candidate, token);
                                if (s) break;
                            } catch (error) {
                                if (token !== generation) throw error;
                            }
                        }
                    }
                    if (!s && this._weatherSource !== 'nmc')
                        s = await meteo(city, token, loc);
                    if (s) {
                        s.locationMethod = 'device';
                        if (loc.city && !s.city)
                            s.city = loc.city;
                    }
                    return s;
                };
                if (wantDevice) {
                    summary = await resolveDeviceWeather();
                    if (!summary) {
                        scope.locationError = '未能读取设备位置，请在系统设置中开启位置服务或点击立即检测';
                        throw new Error('device location unavailable');
                    }
                } else if (wantIpOnly) {
                    summary = await wttr('', token);
                } else if(this._weatherSource==='nmc')summary=await nmc(city,token);
                else if(this._weatherSource==='wttr')summary=await wttr(city,token);
                else if(this._weatherSource==='open-meteo')summary=await (city ? meteo(city,token) : resolveDeviceWeather());
                else {
                    if(!city)summary=await resolveDeviceWeather();
                    if(!summary && city)try{summary=await nmc(city,token);}catch(error){if(token!==generation)throw error;}
                    if(!summary && (city||cachedLocation))try{summary=await meteo(city,token);}catch(error){if(token!==generation)throw error;}
                    if(!summary && !/^https:|^nmc:|^auto:/i.test(city))summary=await wttr(city,token);
                    if(!summary)throw new Error('no matching weather source');
                }
                if (!scope.active || token !== generation)
                    return;
                scope.retrying = false;
                const previous=scope.summary;
                const samples=previous?.city===summary.city && previous.queryCity===summary.queryCity
                    ? previous.samples||[] : [];
                summary.samples=[...samples.filter(x=>x.at> Date.now()-86400000 &&
                    x.at < summary.updatedAtMs-60000), {at:summary.updatedAtMs, temp:summary.temperatureC}].slice(-48);
                scope.summary = summary;
                lastSolarPhase = solarPhase(summary);
                ok = true;
                retryDelay = WEATHER_RETRY_MS;
                const alertKey = summary.alert ? 'alert:' + summary.city :
                    summary.precipitation ? 'precipitation:' + summary.city : '';
                if (this._weatherAlerts && alertKey && alertKey !== lastAlertKey) {
                    this._card(scope, {id: 'weather:alert', kind: 'alert', sourceLabel: '天气',
                        title: summary.alert ? '天气预警' : '当前有降水',
                        subtitle: summary.city + ' · ' + summary.temperatureC + '°C · ' + summary.description,
                        iconName: summary.iconName}, 12_000);
                } else if (!this._weatherAlerts || !alertKey) {
                    this._removeCard(scope, 'weather:alert');
                }
                lastAlertKey = this._weatherAlerts ? alertKey : '';
                this._changed();
            } catch {
                if (scope.active && token === generation && !scope.retrying) {
                    scope.retrying = true;
                    this._changed();
                }
                // Retain the last successful summary; retry rather than wait for the normal interval.
            } finally {
                running = false;
                if (scope.active && online) {
                    if (token !== generation)
                        schedule(1);
                    else if (ok)
                        schedule(this._weatherIntervalMs);
                    else {
                        schedule(Math.min(retryDelay, this._weatherIntervalMs));
                        retryDelay = Math.min(retryDelay * 2, 15 * 60 * 1000);
                    }
                }
            }
        };
        let locationKey = this._weatherCity + ':' + this._weatherSource;
        scope.reschedule = () => {
            if (!running && online) schedule(this._weatherIntervalMs);
        };
        scope.refetch = (force=false) => {
            if (running && !force) return;
            const nextKey = this._weatherCity + ':' + this._weatherSource;
            if (locationKey !== nextKey) {
                locationKey = nextKey;
                cachedLocation = null;
                cachedStation = null;
                cachedStationKey = '';
                scope.summary = null;
                lastAlertKey = '';
                this._removeCard(scope, 'weather:alert');
                this._changed();
            }
            generation++;
            retryDelay = WEATHER_RETRY_MS;
            scope.clearTimer('weather-refresh');
            if (process)
                safely(() => process.force_exit());
            if (!running)
                fetchWeather();
        };
        scope.connect(monitor, 'network-changed', (_monitor, available) => {
            const restored = available && !online;
            online = available;
            scope.offline = !online;
            this._changed();
            if (restored)
                scope.refetch();
        });
        safely(() => scope.subscribe(Gio.DBus.system, 'org.freedesktop.login1',
            'org.freedesktop.login1.Manager', 'PrepareForSleep', '/org/freedesktop/login1', null,
            (_bus, _sender, _path, _iface, _signal, params) => {
                if (params.recursiveUnpack()[0] === false)
                    scope.refetch();
            }));
        const tickSolar = () => {
            const phase=solarPhase(scope.summary);
            if(phase!==lastSolarPhase){lastSolarPhase=phase;this._changed();}
            scope.timer('weather-solar',60000,tickSolar,true);
        };
        scope.timer('weather-solar',60000,tickSolar,true);
        fetchWeather();
    }

    refreshWeather() {
        this._features.get('weather')?.refetch?.();
    }

    getWeatherSummary() {
        const summary = this._features.get('weather')?.summary;
        const scope = this._features.get('weather');
        if (summary)
            return {...summary, offline:!!scope.offline, retrying:!!scope.retrying, locationError: scope.locationError || ''};
        if (scope?.locationError)
            return {offline:!!scope.offline, retrying:!!scope.retrying, locationError: scope.locationError};
        return null;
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
