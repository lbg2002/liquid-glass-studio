import Gio from 'gi://Gio';

const UPOWER_BUS = 'org.freedesktop.UPower';
const UPOWER_PATH = '/org/freedesktop/UPower';
const UPOWER_IFACE = 'org.freedesktop.UPower';
const DISPLAY_DEVICE_PATH = '/org/freedesktop/UPower/devices/DisplayDevice';
const DEVICE_IFACE = 'org.freedesktop.UPower.Device';

const PPD_BUS = 'org.freedesktop.UPower.PowerProfiles';
const PPD_PATH = '/org/freedesktop/UPower/PowerProfiles';
const PPD_IFACE = 'org.freedesktop.UPower.PowerProfiles';

export class PowerMonitor {
    constructor(onChange) {
        this._onChange = onChange;
        this._destroyed = false;
        this._proxies = [];
        this._signalIds = [];
        this._state = {
            onBattery: false,
            onBatteryKnown: false,
            powerProfileKnown: false,
            batteryPercent: -1,
            hasBattery: false,
            powerProfile: 'balanced',
        };
        this._initProxies();
    }

    get state() {
        return { ...this._state };
    }

    _emitIfChanged(patch) {
        if (this._destroyed)
            return;
        let changed = false;
        for (const [k, v] of Object.entries(patch)) {
            if (this._state[k] !== v) {
                this._state[k] = v;
                changed = true;
            }
        }
        if (changed)
            this._onChange?.(this.state);
    }

    _watchProxy(busType, busName, objectPath, ifaceName, reader) {
        Gio.DBusProxy.new_for_bus(
            busType,
            Gio.DBusProxyFlags.NONE,
            null,
            busName,
            objectPath,
            ifaceName,
            null,
            (_source, res) => {
                if (this._destroyed)
                    return;
                try {
                    const proxy = Gio.DBusProxy.new_for_bus_finish(res);
                    if (this._destroyed)
                        return;
                    this._proxies.push(proxy);
                    reader(proxy);
                    const id = proxy.connect('g-properties-changed', () => reader(proxy));
                    this._signalIds.push([proxy, id]);
                    const ownerId=proxy.connect('notify::g-name-owner',()=>reader(proxy));
                    this._signalIds.push([proxy,ownerId]);
                } catch (_err) {
                    // System daemon unavailable; keep safe defaults.
                }
            }
        );
    }

    _initProxies() {
        this._watchProxy(
            Gio.BusType.SYSTEM,
            UPOWER_BUS,
            UPOWER_PATH,
            UPOWER_IFACE,
            proxy => {
                const v = proxy.get_cached_property('OnBattery');
                const known=Boolean(proxy.get_name_owner()&&v);
                this._emitIfChanged(known?{onBattery:Boolean(v.unpack()),onBatteryKnown:true}:{onBatteryKnown:false});
            }
        );

        this._watchProxy(
            Gio.BusType.SYSTEM,
            UPOWER_BUS,
            DISPLAY_DEVICE_PATH,
            DEVICE_IFACE,
            proxy => {
                const isPresentVar = proxy.get_cached_property('IsPresent');
                const pctVar = proxy.get_cached_property('Percentage');
                const hasBattery = isPresentVar ? Boolean(isPresentVar.unpack()) : false;
                const batteryPercent = hasBattery && pctVar ? Number(pctVar.unpack()) : -1;
                this._emitIfChanged({ hasBattery, batteryPercent });
            }
        );

        this._watchProxy(
            Gio.BusType.SYSTEM,
            PPD_BUS,
            PPD_PATH,
            PPD_IFACE,
            proxy => {
                const v = proxy.get_cached_property('ActiveProfile');
                const value=v?String(v.unpack()):'';
                const known=Boolean(proxy.get_name_owner()&&['performance','balanced','power-saver'].includes(value));
                this._emitIfChanged(known?{powerProfile:value,powerProfileKnown:true}:{powerProfileKnown:false});
            }
        );
    }

    destroy() {
        this._destroyed = true;
        this._onChange = null;
        for (const [proxy, id] of this._signalIds) {
            try {
                proxy.disconnect(id);
            } catch (_e) {
                // Ignore disconnect errors on shutdown
            }
        }
        this._signalIds = [];
        this._proxies = [];
    }
}
