import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

export const PROPERTIES = 'org.freedesktop.DBus.Properties';

export function safely(callback) {
    try {
        return callback();
    } catch {
        return undefined;
    }
}

export function gioAsync(object, method, finish, ...args) {
    return new Promise((resolve, reject) => {
        object[method](...args, (source, result) => {
            try {
                resolve((source ?? object)[finish](result));
            } catch (error) {
                reject(error);
            }
        });
    });
}

export class ProviderScope {
    constructor() {
        this.cancellable = new Gio.Cancellable();
        this.active = true;
        this._cleanups = [];
        this._timers = new Map();
    }

    defer(cleanup) {
        this._cleanups.push(cleanup);
    }

    connect(object, signal, callback) {
        if (!object?.connect)
            return;
        const id = safely(() => object.connect(signal, (...args) => {
            if (this.active)
                callback(...args);
        }));
        if (id)
            this.defer(() => object.disconnect(id));
    }

    subscribe(bus, name, iface, signal, path, arg, callback) {
        const id = bus.signal_subscribe(name, iface, signal, path, arg,
            Gio.DBusSignalFlags.NONE, (...args) => {
                if (this.active)
                    callback(...args);
            });
        this.defer(() => bus.signal_unsubscribe(id));
    }

    timer(key, delayMs, callback, seconds = false) {
        this.clearTimer(key);
        if (!this.active)
            return;
        const run = () => {
            this._timers.delete(key);
            if (this.active)
                callback();
            return GLib.SOURCE_REMOVE;
        };
        const id = seconds
            ? GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, Math.ceil(delayMs / 1000), run)
            : GLib.timeout_add(GLib.PRIORITY_DEFAULT, delayMs, run);
        this._timers.set(key, id);
    }

    clearTimer(key) {
        if (this._timers.has(key)) {
            GLib.Source.remove(this._timers.get(key));
            this._timers.delete(key);
        }
    }

    destroy() {
        this.active = false;
        this.cancellable.cancel();
        for (const key of this._timers.keys())
            this.clearTimer(key);
        for (const cleanup of this._cleanups.reverse())
            safely(cleanup);
        this._cleanups.length = 0;
    }
}

export function callBus(bus, name, path, iface, method, params, scope,
    flags = Gio.DBusCallFlags.NO_AUTO_START) {
    return new Promise((resolve, reject) => {
        bus.call(name, path, iface, method, params, null, flags, 4000,
            scope.cancellable, (connection, result) => {
                try {
                    resolve(connection.call_finish(result).recursiveUnpack());
                } catch (error) {
                    reject(error);
                }
            });
    });
}

export async function watchProxy(scope, bus, name, path, iface, update) {
    const proxy = new Gio.DBusProxy({
        g_connection: bus,
        g_name: name,
        g_object_path: path,
        g_interface_name: iface,
        g_flags: Gio.DBusProxyFlags.DO_NOT_AUTO_START | Gio.DBusProxyFlags.GET_INVALIDATED_PROPERTIES,
    });
    await gioAsync(proxy, 'init_async', 'init_finish', GLib.PRIORITY_DEFAULT, scope.cancellable);
    if (!scope.active)
        return;
    scope.connect(proxy, 'g-properties-changed', () => update(proxy));
    scope.connect(proxy, 'notify::g-name-owner', () => update(proxy));
    update(proxy);
}

export function property(proxy, name) {
    return proxy?.g_name_owner ? proxy.get_cached_property(name)?.recursiveUnpack() : undefined;
}

export function watchObjects(scope, bus, name, path, update) {
    Gio.DBusObjectManagerClient.new(bus, Gio.DBusObjectManagerClientFlags.DO_NOT_AUTO_START,
        name, path, null, scope.cancellable, (_source, result) => {
            const manager = safely(() => Gio.DBusObjectManagerClient.new_finish(result));
            if (!manager || !scope.active)
                return;
            const sync = () => update(manager.get_objects());
            for (const signal of ['object-added', 'object-removed', 'interface-added',
                'interface-removed', 'interface-proxy-properties-changed'])
                scope.connect(manager, signal, sync);
            update(manager.get_objects(), true);
        });
}

export function removeCard(scope, id, changed) {
    scope.clearTimer(id);
    if (scope.cards.delete(id))
        changed();
}

export function putCard(scope, card, duration, changed) {
    if (!scope.active)
        return;
    scope.cards.set(card.id, card);
    if (duration)
        scope.timer(card.id, duration, () => removeCard(scope, card.id, changed));
    changed();
}
