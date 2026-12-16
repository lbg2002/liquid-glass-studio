import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {buildPrivacyActivity} from '../islandLogic.js';
import {PROPERTIES, ProviderScope, callBus, gioAsync, property, putCard, removeCard,
    safely, watchObjects, watchProxy} from './providerScope.js';

const BLUEZ_DEVICE = 'org.bluez.Device1';
const BLUEZ_BATTERY = 'org.bluez.Battery1';
const UPOWER = 'org.freedesktop.UPower';
const POWER_PATH = '/org/freedesktop/UPower';
const PROFILES = [
    [`${UPOWER}.PowerProfiles`, `${POWER_PATH}/PowerProfiles`],
    ['net.hadess.PowerProfiles', '/net/hadess/PowerProfiles'],
];
const NM = 'org.freedesktop.NetworkManager';
const NM_PATH = '/org/freedesktop/NetworkManager';
const HIGH_DRAIN_MS = 30_000;
const EMPTY_PRIVACY = {micActive: false, cameraActive: false, screenShareActive: false};
const EMPTY_NETWORK = {online: false, metered: false, vpnActive: false, lanIp: null};
const EMPTY_AUDIO = {defaultSinkId: null, muted: false, volumeFrac: 0, micMuted: false};

async function batteryThresholds(scope) {
    const files = new Map();
    for (const [path, attributes] of [
        ['/sys/class/power_supply', ['charge_control_end_threshold', 'charge_stop_threshold']],
        ['/sys/devices/platform/smapi', ['stop_charge_thresh']],
    ]) {
        if (!scope.active)
            break;
        const root = Gio.File.new_for_path(path);
        const enumerator = await gioAsync(root, 'enumerate_children_async', 'enumerate_children_finish',
            'standard::name', Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, scope.cancellable).catch(() => null);
        if (!enumerator)
            continue;
        try {
            while (scope.active) {
                const batch = await gioAsync(enumerator, 'next_files_async', 'next_files_finish',
                    32, GLib.PRIORITY_DEFAULT, scope.cancellable);
                if (!batch.length)
                    break;
                for (const info of batch) {
                    const name = info.get_name();
                    if (!/^BAT[\w-]*$/.test(name) || files.has(name))
                        continue;
                    for (const attribute of attributes) {
                        const file = root.get_child(name).get_child(attribute);
                        try {
                            const access = await gioAsync(file, 'query_info_async', 'query_info_finish',
                                'access::can-write', Gio.FileQueryInfoFlags.NONE,
                                GLib.PRIORITY_DEFAULT, scope.cancellable);
                            const [, contents] = await gioAsync(file, 'load_contents_async', 'load_contents_finish',
                                scope.cancellable);
                            const threshold = Number.parseInt(new TextDecoder().decode(contents), 10);
                            if (Number.isFinite(threshold)) {
                                files.set(name, {file, writable: access.get_attribute_boolean('access::can-write'), threshold});
                                break;
                            }
                        } catch {
                            if (!scope.active)
                                return [];
                        }
                    }
                }
            }
        } finally {
            await gioAsync(enumerator, 'close_async', 'close_finish', GLib.PRIORITY_DEFAULT, null).catch(() => {});
        }
    }
    return [...files.values()];
}

export class HardwareProvider {
    constructor({onChanged, onToastActivity, onPrivacyChanged} = {}) {
        this._onChanged = onChanged;
        this._onToastActivity = onToastActivity;
        this._onPrivacyChanged = onPrivacyChanged;
        this._features = new Map();
    }

    configure(options = {}) {
        const oldPrivacy = this._features.get('privacy');
        const screenOnly = options.privacy === 'screen-only';
        if (options.privacy && oldPrivacy && oldPrivacy.screenOnly !== screenOnly)
            this._stop('privacy');
        const starters = {bluetooth: this._startBluetooth, audioMixer: this._startAudio,
            powerEvents: this._startPower, usbMount: this._startMounts, network: this._startNetwork,
            privacy: this._startPrivacy};
        for (const [name, start] of Object.entries(starters)) {
            if (!options[name] && this._stop(name)) {
                if (name === 'privacy')
                    this._onPrivacyChanged?.(this.getPrivacyState());
                this._changed();
            } else if (options[name] && !this._features.has(name)) {
                const scope = new ProviderScope();
                scope.cards = new Map();
                if (name === 'privacy')
                    scope.screenOnly = screenOnly;
                this._features.set(name, scope);
                try {
                    Promise.resolve(start.call(this, scope)).catch(() => this._failed(name, scope));
                } catch {
                    this._failed(name, scope);
                }
            }
        }
    }

    _failed(name, scope) {
        if (scope.active && this._stop(name))
            this._changed();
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
        this._onChanged?.();
    }

    _card(scope, card, duration, toast = true) {
        putCard(scope, card, duration, () => this._changed());
        if (toast && scope.active)
            this._onToastActivity?.(card);
    }

    _startBluetooth(scope) {
        let previous = new Map();
        const cardFor = (path, device) => ({
            id: `bt:${path}`, kind: 'dbus', sourceLabel: '蓝牙设备', title: device.name,
            subtitle: !device.connected ? '已断开' : device.battery >= 0 ? `电量 ${device.battery}%` : '已连接',
            progress: device.connected && device.battery >= 0 ? device.battery / 100 : undefined,
            iconName: device.icon || 'bluetooth-active-symbolic',
        });
        watchObjects(scope, Gio.DBus.system, 'org.bluez', '/', (objects, initial) => {
            const devices = new Map();
            for (const object of objects) {
                const device = object.get_interface(BLUEZ_DEVICE);
                if (!device)
                    continue;
                const path = object.get_object_path();
                const current = {
                    connected: property(device, 'Connected') === true,
                    name: property(device, 'Alias') || property(device, 'Name') || '蓝牙设备',
                    icon: property(device, 'Icon'),
                    battery: property(object.get_interface(BLUEZ_BATTERY), 'Percentage') ?? -1,
                };
                devices.set(path, current);
                const before = previous.get(path);
                if (!initial && (before?.connected ?? false) !== current.connected) {
                    this._card(scope, cardFor(path, current), 5000);
                } else if (current.connected && before && before.battery !== current.battery &&
                    scope.cards.has(`bt:${path}`)) {
                    scope.cards.set(`bt:${path}`, cardFor(path, current));
                    this._changed();
                }
            }
            for (const [path, device] of previous) {
                if (device.connected && !devices.has(path))
                    this._card(scope, cardFor(path, {...device, connected: false}), 5000);
            }
            const connected=[...devices.values()].filter(d=>d.connected).slice(0,5);
            const changed=JSON.stringify(connected)!==JSON.stringify(scope.connected);
            scope.connected=connected;
            previous = devices;
            if(changed)this._changed();
        });
    }

    async _startAudio(scope) {
        const {default: Gvc} = await import('gi://Gvc?version=1.0');
        if (!scope.active)
            return;
        const control = scope.control = new Gvc.MixerControl({name: 'LiquidShell'});
        scope.outputs = new Map();
        const watched = new Map();
        scope.defer(() => control.close());
        scope.defer(() => {
            for (const streamScope of watched.values())
                streamScope.destroy();
            watched.clear();
            scope.outputs.clear();
        });
        const sync = () => {
            const streams = new Set([control.get_default_sink(), control.get_default_source(),
                ...(control.get_sink_inputs() ?? [])].filter(Boolean));
            for (const [stream, streamScope] of watched) {
                if (!streams.has(stream)) {
                    streamScope.destroy();
                    watched.delete(stream);
                }
            }
            for (const stream of streams) {
                if (watched.has(stream))
                    continue;
                const streamScope = new ProviderScope();
                watched.set(stream, streamScope);
                for (const prop of ['volume', 'is-muted', 'name', 'description', 'icon-name'])
                    streamScope.connect(stream, `notify::${prop}`, () => this._changed());
            }
            this._changed();
        };
        for (const signal of ['state-changed', 'stream-added', 'stream-removed', 'stream-changed',
            'default-sink-changed', 'default-source-changed', 'active-output-update'])
            scope.connect(control, signal, sync);
        scope.connect(control, 'output-added', (_control, id) => {
            const device = control.lookup_output_id(id);
            if (device)
                scope.outputs.set(id, device);
            sync();
        });
        scope.connect(control, 'output-removed', (_control, id) => {
            scope.outputs.delete(id);
            sync();
        });
        control.open();
    }

    getAudioState() {
        const scope = this._features.get('audioMixer');
        const control = scope?.control;
        return (control && safely(() => {
            const sink = control.get_default_sink();
            const defaultSinkId = sink ? control.lookup_device_from_stream(sink)?.get_id() ?? null : null;
            const max = control.get_vol_max_norm() || 1;
            return {
                defaultSinkId, muted: sink?.get_is_muted() ?? false,
                volumeFrac: (sink?.get_volume() ?? 0) / max,
                micMuted: control.get_default_source()?.get_is_muted() ?? false,
                sinks: [...scope.outputs].map(([id, device]) => ({
                    id, name: device.get_description(), description: device.get_origin(),
                    iconName: device.get_icon_name(), isDefault: id === defaultSinkId,
                })),
                streams: (control.get_sink_inputs() ?? []).filter(stream => !stream.is_event_stream()).map(stream => ({
                    id: stream.get_id(), name: stream.get_name(),
                    appName: stream.get_application_id() || stream.get_name(), iconName: stream.get_icon_name(),
                    volumeFrac: stream.get_volume() / max, muted: stream.get_is_muted(),
                })),
            };
        })) || {...EMPTY_AUDIO, sinks: [], streams: []};
    }

    setOutputSink(id) {
        const scope = this._features.get('audioMixer');
        const device = scope?.outputs?.get(Number(id));
        return Boolean(device && safely(() => {
            scope.control.change_output(device);
            return true;
        }));
    }

    _setVolume(control, stream, frac) {
        if (!stream || !Number.isFinite(frac))
            return null;
        const max = control.get_vol_max_norm();
        if (!max)
            return null;
        const volume = Math.round(Math.min(1, Math.max(0, frac)) * max);
        if (stream.set_volume(volume))
            stream.push_volume();
        return stream.get_volume() / max;
    }

    setStreamVolume(id, frac) {
        const control = this._features.get('audioMixer')?.control;
        return safely(() => this._setVolume(control,
            control?.get_sink_inputs()?.find(stream => stream.get_id() === Number(id)), frac)) ?? null;
    }

    toggleStreamMute(id) {
        const control = this._features.get('audioMixer')?.control;
        return safely(() => {
            const stream = control?.get_sink_inputs()?.find(item => item.get_id() === Number(id));
            return stream?.change_is_muted(!stream.get_is_muted()) ?? false;
        }) ?? false;
    }

    adjustDefaultVolume(deltaFrac) {
        const control = this._features.get('audioMixer')?.control;
        return safely(() => {
            const sink = control?.get_default_sink();
            if (!sink)
                return null;
            const current = sink.get_volume() / (control.get_vol_max_norm() || 1);
            return this._setVolume(control, sink, current + deltaFrac) ?? current;
        }) ?? 0;
    }

    toggleMicMute() {
        return safely(() => {
            const source = this._features.get('audioMixer')?.control?.get_default_source();
            return source?.change_is_muted(!source.get_is_muted()) ?? false;
        }) ?? false;
    }

    _startPower(scope) {
        scope.profiles = new Map();
        scope.thresholds = [];
        const probe = async () => {
            const attempt = scope.thresholdProbe = {};
            const files = await batteryThresholds(scope).catch(() => []);
            if (scope.active && scope.thresholdProbe === attempt) {
                scope.thresholds = files;
                this._changed();
            }
        };
        probe();
        const bus = safely(() => Gio.DBus.system);
        if (!bus)
            return;
        for (const signal of ['DeviceAdded', 'DeviceRemoved'])
            scope.subscribe(bus, UPOWER, UPOWER, signal, POWER_PATH, null, probe);
        watchProxy(scope, bus, UPOWER, POWER_PATH, UPOWER, proxy => {
            const onBattery = property(proxy, 'OnBattery');
            const before = scope.onBattery;
            scope.onBattery = onBattery;
            if (before !== undefined && onBattery !== undefined && before !== onBattery) {
                this._card(scope, {id: 'power:ac', kind: 'status', sourceLabel: '电源',
                    title: onBattery ? '已断开电源' : '已连接电源',
                    iconName: onBattery ? 'battery-symbolic' : 'battery-good-charging-symbolic'}, 4000);
            }
            if (before !== onBattery)
                this._syncPowerAlerts(scope);
            this._changed();
        }).catch(() => {});
        watchProxy(scope, bus, UPOWER, `${POWER_PATH}/devices/DisplayDevice`, `${UPOWER}.Device`, proxy => {
            scope.display = proxy;
            this._syncPowerAlerts(scope);
            this._changed();
        }).catch(() => {});
        for (const [name, path] of PROFILES) {
            watchProxy(scope, bus, name, path, name, proxy => {
                scope.profiles.set(name, proxy);
                this._changed();
            }).catch(() => {});
        }
    }

    _syncPowerAlerts(scope) {
        if (!scope.active)
            return;
        const state = this.getPowerState();
        const warn = (id, title, subtitle) => this._card(scope, {id, title, subtitle,
            kind: 'alert', sourceLabel: '电源', iconName: 'battery-caution-symbolic',
            actions: [{id: 'power-saver', label: '节能模式'}]}, 0);
        if (state.onBattery && state.percentage !== null && state.percentage <= 15) {
            if (!scope.cards.has('power:low'))
                warn('power:low', '电池电量低', `剩余 ${Math.round(state.percentage)}%`);
        } else {
            removeCard(scope, 'power:low', () => this._changed());
        }
        const highDrain = state.onBattery && state.energyRateW > 28;
        if (highDrain && !scope.highDrain)
            scope.timer('high-drain', HIGH_DRAIN_MS, () => warn('power:drain', '电池耗电过高', '持续超过 28 W'), true);
        if (!highDrain) {
            scope.clearTimer('high-drain');
            removeCard(scope, 'power:drain', () => this._changed());
        }
        scope.highDrain = highDrain;
    }

    _powerProfileProxy(scope) {
        return PROFILES.map(([name]) => scope?.profiles?.get(name)).find(proxy => proxy?.g_name_owner);
    }

    getPowerState() {
        const scope = this._features.get('powerEvents');
        const display = scope?.display;
        const present = property(display, 'IsPresent') !== false;
        return {
            onBattery: scope?.onBattery ?? false,
            percentage: (present ? property(display, 'Percentage') : undefined) ?? null,
            energyRateW: property(display, 'EnergyRate') ?? null,
            timeToFullSec: property(display, 'TimeToFull') ?? null,
            timeToEmptySec: property(display, 'TimeToEmpty') ?? null,
            profile: property(this._powerProfileProxy(scope), 'ActiveProfile') ?? null,
            chargeLimitEnabled: Boolean(scope?.thresholds?.length &&
                scope.thresholds.every(item => item.threshold <= 80)),
            chargeLimitSupported: Boolean(scope?.thresholds?.length),
        };
    }

    async setPowerProfile(profile) {
        const scope = this._features.get('powerEvents');
        const proxy = this._powerProfileProxy(scope);
        if (!proxy || !['power-saver', 'balanced', 'performance'].includes(profile))
            return {ok: false, reason: 'Power profile unavailable'};
        try {
            const iface = proxy.g_interface_name;
            await callBus(proxy.g_connection, proxy.g_name, proxy.g_object_path, PROPERTIES, 'Set',
                new GLib.Variant('(ssv)', [iface, 'ActiveProfile', new GLib.Variant('s', profile)]), scope);
            return {ok: true};
        } catch {
            return {ok: false, reason: 'Could not set power profile'};
        }
    }

    async setChargeLimit80(enabled) {
        const scope = this._features.get('powerEvents');
        if (!scope?.thresholds?.length)
            return {ok: false, reason: 'Charge threshold unavailable'};
        if (scope.thresholds.some(item => !item.writable))
            return {ok: false, reason: 'Charge threshold requires elevated permissions'};
        if (scope.writingThreshold)
            return {ok: false, reason: 'Charge threshold update already in progress'};
        scope.writingThreshold = true;
        const threshold = enabled ? 80 : 100;
        try {
            for (const item of scope.thresholds) {
                if (!scope.active)
                    return {ok: false, reason: 'Power monitoring disabled'};
                if (item.threshold === threshold)
                    continue;
                const process = Gio.Subprocess.new(['tee', '--', item.file.get_path()],
                    Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_SILENCE |
                    Gio.SubprocessFlags.STDERR_SILENCE);
                const cancelId = scope.cancellable.connect(() => safely(() => process.force_exit()));
                try {
                    await gioAsync(process, 'communicate_utf8_async', 'communicate_utf8_finish',
                        `${threshold}\n`, scope.cancellable);
                    if (!process.get_successful())
                        return {ok: false, reason: 'Could not write charge threshold'};
                    item.threshold = threshold;
                } finally {
                    if (cancelId)
                        scope.cancellable.disconnect(cancelId);
                }
            }
            return {ok: true};
        } catch {
            return {ok: false, reason: 'Could not write charge threshold'};
        } finally {
            scope.writingThreshold = false;
            if (scope.active)
                this._changed();
        }
    }

    _startMounts(scope) {
        const monitor = Gio.VolumeMonitor.get();
        scope.mounts = new Map();
        const idFor = mount => `usb:${mount.get_root().get_uri()}`;
        scope.connect(monitor, 'mount-added', (_monitor, mount) => {
            const drive = mount.get_drive();
            const ejectable = mount.can_eject() || mount.can_unmount();
            if (mount.is_shadowed() || !ejectable ||
                !(mount.can_eject() || drive?.is_removable() || drive?.is_media_removable() ||
                    drive?.can_eject() || mount.get_volume()?.can_eject()))
                return;
            const id = idFor(mount);
            scope.mounts.set(id, mount);
            this._card(scope, {id, kind: 'status', sourceLabel: '外接设备', title: mount.get_name(),
                subtitle: '已挂载', iconName: 'drive-removable-media-symbolic',
                actions: [{id: 'open', label: '打开'}, {id: 'eject', label: '弹出'}]}, 0);
        });
        scope.connect(monitor, 'mount-removed', (_monitor, mount) => {
            const id = idFor(mount);
            scope.mounts.delete(id);
            removeCard(scope, id, () => this._changed());
        });
        scope.defer(() => scope.mounts.clear());
    }

    async openMount(mountId) {
        const scope = this._features.get('usbMount');
        const mount = scope?.mounts.get(mountId);
        if (!mount)
            return false;
        try {
            return await new Promise(resolve => Gio.AppInfo.launch_default_for_uri_async(
                mount.get_root().get_uri(), null, scope.cancellable, (_source, result) =>
                    resolve(safely(() => Gio.AppInfo.launch_default_for_uri_finish(result)) ?? false)));
        } catch {
            return false;
        }
    }

    async ejectMount(mountId) {
        const scope = this._features.get('usbMount');
        const mount = scope?.mounts.get(mountId);
        if (!mount)
            return false;
        try {
            const method = mount.can_eject() ? 'eject' : 'unmount';
            return await gioAsync(mount, `${method}_with_operation`, `${method}_with_operation_finish`,
                Gio.MountUnmountFlags.NONE, null, scope.cancellable);
        } catch {
            return false;
        }
    }

    _startNetwork(scope) {
        const monitor = Gio.NetworkMonitor.get_default();
        const sync = () => {
            const before = scope.state;
            const state = scope.state = {...EMPTY_NETWORK, ...scope.details,
                online: monitor.get_network_available(), metered: monitor.get_network_metered()};
            if (before && ((!before.online && state.online) || (!before.vpnActive && state.vpnActive))) {
                const vpn = !before.vpnActive && state.vpnActive;
                this._card(scope, {id: 'network:connection', kind: 'status', sourceLabel: '网络',
                    title: vpn ? 'VPN 已连接' : '网络已恢复',
                    iconName: vpn ? 'network-vpn-symbolic' : 'network-transmit-receive-symbolic'}, 4000);
            } else if (!before || Object.keys(state).some(key => state[key] !== before[key])) {
                this._changed();
            }
        };
        scope.connect(monitor, 'network-changed', sync);
        scope.connect(monitor, 'notify::network-metered', sync);
        sync();
        const bus = safely(() => Gio.DBus.system);
        if (!bus)
            return;
        let initial = true;
        const refresh = async () => {
            const proxy = scope.networkProxy;
            const attempt = scope.networkAttempt = {};
            const all = async (path, iface) => {
                if (!scope.active || !path || path === '/')
                    return {};
                const [props] = await callBus(bus, NM, path, PROPERTIES, 'GetAll',
                    new GLib.Variant('(s)', [iface]), scope).catch(() => [{}]);
                return props;
            };
            const active = await Promise.all((property(proxy, 'ActiveConnections') ?? []).map(async path =>
                [path, await all(path, `${NM}.Connection.Active`)]));
            const primary = active.find(([path]) => path === property(proxy, 'PrimaryConnection'))?.[1] ??
                active.find(([, connection]) => connection.Default && !connection.Vpn)?.[1];
            const ipv4 = await all(primary?.Ip4Config, `${NM}.IP4Config`);
            const ipv6 = ipv4.AddressData?.[0] ? {} : await all(primary?.Ip6Config, `${NM}.IP6Config`);
            if (!scope.active || scope.networkAttempt !== attempt)
                return;
            scope.details = {
                vpnActive: active.some(([, connection]) => connection.State === 2 &&
                    (connection.Vpn || connection.Type === 'wireguard')),
                lanIp: ipv4.AddressData?.[0]?.address ?? ipv6.AddressData?.[0]?.address ?? null,
            };
            if (initial) {
                scope.state = {...scope.state, ...scope.details};
                initial = false;
                this._changed();
            } else {
                sync();
            }
        };
        const refreshSafely = () => refresh().catch(() => {});
        for (const iface of [`${NM}.Connection.Active`, `${NM}.IP4Config`, `${NM}.IP6Config`])
            scope.subscribe(bus, NM, PROPERTIES, 'PropertiesChanged', null, iface, refreshSafely);
        watchProxy(scope, bus, NM, NM_PATH, NM, proxy => {
            scope.networkProxy = proxy;
            refreshSafely();
        }).catch(() => {});
    }

    getConnectedDevices() {
        return this._features.get('bluetooth')?.connected ?? [];
    }

    getNetworkSummary() {
        return {...(this._features.get('network')?.state ?? EMPTY_NETWORK)};
    }

    _startPrivacy(scope) {
        const bound = new WeakSet();
        const cameraMonitor = !scope.screenOnly && typeof Shell.CameraMonitor === 'function'
            ? safely(() => new Shell.CameraMonitor())
            : null;
        if (cameraMonitor) {
            // ProviderScope tears down in reverse order. Disconnect the
            // listener before disposing this locally owned GObject.
            scope.defer(() => cameraMonitor.run_dispose());
            scope.connect(cameraMonitor, 'notify::cameras-in-use', () => sync());
        }

        const findByIconName = pattern => {
            const box = Main.panel?.statusArea?.quickSettings?._indicators;
            const matched = [];
            for (const item of box?.get_children?.() ?? []) {
                const stack = [item, ...(item.get_children?.() ?? [])];
                for (const node of stack) {
                    if (typeof node.icon_name === 'string' && pattern.test(node.icon_name))
                        matched.push(node);
                }
            }
            return matched;
        };

        const collectTargets = () => {
            const statusArea = Main.panel?.statusArea;
            const settings = statusArea?.quickSettings;
            const volInd = settings?._volumeInput?._indicator ?? null;
            const legacyMic = settings?._microphone?._indicator ?? settings?._microphone ?? null;
            const directCam = settings?._camera?._indicator ?? settings?._camera ?? null;
            const directScreen = settings?._remoteAccess?._indicator ?? null;

            const micActors = new Set(scope.screenOnly ? [] :
                [volInd, legacyMic, ...findByIconName(/microphone|audio-input/)].filter(Boolean));
            const camActors = new Set(scope.screenOnly ? [] :
                [directCam, ...findByIconName(/camera/)].filter(Boolean));
            const screenActors = new Set(
                [statusArea?.screenSharing, directScreen, ...findByIconName(/screen-shared|media-record/)].filter(Boolean),
            );
            return {settings, volInd, micActors, camActors, screenActors};
        };

        const bindOnce = (obj, signal, handler) => {
            if (!obj || bound.has(obj))
                return false;
            scope.connect(obj, signal, handler);
            return true;
        };

        const bindAll = () => {
            const {settings, micActors, camActors, screenActors} = collectTargets();
            const indBox = settings?._indicators;
            if (indBox && !bound.has(indBox)) {
                bound.add(indBox);
                scope.connect(indBox, 'child-added', () => {
                    bindAll();
                    sync();
                });
                scope.connect(indBox, 'child-removed', () => {
                    bindAll();
                    sync();
                });
            }
            const inputSlider = settings?._volumeInput?._input;
            if (!scope.screenOnly && inputSlider && !bound.has(inputSlider)) {
                bound.add(inputSlider);
                scope.connect(inputSlider, 'stream-updated', () => sync());
            }
            for (const actor of new Set([...micActors, ...camActors, ...screenActors])) {
                if (bound.has(actor))
                    continue;
                bound.add(actor);
                scope.connect(actor, 'notify::visible', () => sync());
                scope.connect(actor, 'notify::style-class', () => sync());
            }
            if (Main.screenshotUI)
                bindOnce(Main.screenshotUI, 'notify::screencast-in-progress', () => sync()) && bound.add(Main.screenshotUI);
        };

        const sync = () => {
            const {settings, volInd, micActors, camActors, screenActors} = collectTargets();
            let micActive = false;
            for (const actor of micActors) {
                if (!actor?.visible)
                    continue;
                if (actor === volInd) {
                    const isMuted = settings?._volumeInput?._input?.stream?.is_muted;
                    if (actor.has_style_class_name?.('privacy-indicator') || isMuted === false) {
                        micActive = true;
                        break;
                    }
                } else {
                    micActive = true;
                    break;
                }
            }
            const cameraActive = [...camActors].some(item => item.visible) ||
                Boolean(cameraMonitor?.cameras_in_use);
            const screenShareActive = [...screenActors].some(item => item.visible) ||
                Boolean(Main.screenshotUI?.screencast_in_progress);

            const state = {micActive, cameraActive, screenShareActive};
            if (scope.state && Object.keys(state).every(key => state[key] === scope.state[key]))
                return;
            scope.state = state;
            this._onPrivacyChanged?.({...state});

            if (scope.screenOnly)
                return;
            const card = buildPrivacyActivity(state);
            if (card)
                putCard(scope, card, 0, () => this._changed());
            else
                removeCard(scope, 'privacy:active', () => this._changed());
        };

        if (Main.layoutManager) {
            scope.connect(Main.layoutManager, 'startup-complete', () => {
                bindAll();
                sync();
            });
        }
        scope.timer('privacy-late-bind', 1500, () => {
            bindAll();
            sync();
        });
        bindAll();
        sync();
    }

    getPrivacyState() {
        return {...(this._features.get('privacy')?.state ?? EMPTY_PRIVACY)};
    }
}
