import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const ISLAND_BUS_NAME = 'io.github.lbg2002.LiquidShell';
const ISLAND_DBUS_PATH = '/io/github/lbg2002/LiquidShell/Island';

const ISLAND_IFACE_XML = `
<node>
  <interface name="io.github.lbg2002.LiquidShell.Island">
    <method name="UpsertActivity">
      <arg type="s" direction="in" name="appId"/>
      <arg type="s" direction="in" name="payloadJson"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ClearActivity">
      <arg type="s" direction="in" name="appId"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ListActivities">
      <arg type="s" direction="out" name="activitiesJson"/>
    </method>
    <method name="SendTestActivity">
      <arg type="b" direction="out" name="ok"/>
    </method>
  </interface>
</node>`;

export class DbusActivityProvider {
    constructor(onChanged) {
        this._onChanged = onChanged;
        this._running = false;
        this._activities = new Map(); // appId -> record
        this._ttlTimers = new Map();  // appId -> sourceId
        this._dbusImpl = null;
        this._dbusNameId = 0;
        this._ownerSubId = 0;
    }

    start() {
        if (this._running)
            return;
        this._running = true;

        this._dbusImpl = Gio.DBusExportedObject.wrapJSObject(ISLAND_IFACE_XML, this);
        this._dbusImpl.export(Gio.DBus.session, ISLAND_DBUS_PATH);
        this._dbusNameId = Gio.bus_own_name(
            Gio.BusType.SESSION,
            ISLAND_BUS_NAME,
            Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE,
            null,
            null,
            null,
        );

        // Instant cleanup when a sender app quits or crashes (zero polling)
        this._ownerSubId = Gio.DBus.session.signal_subscribe(
            'org.freedesktop.DBus',
            'org.freedesktop.DBus',
            'NameOwnerChanged',
            '/org/freedesktop/DBus',
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running)
                    return;
                const [name, _oldOwner, newOwner] = params.deepUnpack();
                if (!newOwner && name?.startsWith(':')) {
                    let removed = false;
                    for (const [appId, rec] of [...this._activities.entries()]) {
                        if (rec.sender === name && !rec.ephemeralTtl) {
                            this._cancelTtl(appId);
                            this._activities.delete(appId);
                            removed = true;
                        }
                    }
                    if (removed)
                        this._emit();
                }
            },
        );
    }

    getActivities() {
        return Array.from(this._activities.values());
    }

    _emit() {
        if (this._running)
            this._onChanged?.(this.getActivities());
    }

    _cancelTtl(appId) {
        const id = this._ttlTimers.get(appId);
        if (id) {
            GLib.source_remove(id);
            this._ttlTimers.delete(appId);
        }
    }

    upsertActivity(appId, payload, sender = '') {
        if (!appId || typeof appId !== 'string' || !payload || typeof payload !== 'object')
            return false;

        this._cancelTtl(appId);
        const ttlMs = Number(payload.ttlMs) || 0;
        const hasTtl = ttlMs > 0 && ttlMs <= 600000;
        const rec = {
            appId,
            sender,
            ephemeralTtl: hasTtl,
            mprisBusName: typeof payload.mprisBusName === 'string' ? payload.mprisBusName : '',
            title: typeof payload.title === 'string' ? payload.title.trim() : '',
            subtitle: typeof payload.subtitle === 'string' ? payload.subtitle.trim() : '',
            lyric: typeof payload.lyric === 'string' ? payload.lyric.trim() : '',
            nextLyric: typeof payload.nextLyric === 'string' ? payload.nextLyric.trim() : '',
            coverUri: typeof payload.coverUri === 'string' ? payload.coverUri.trim() : '',
            coverPath: typeof payload.coverPath === 'string' ? payload.coverPath.trim() : '',
            iconName: typeof payload.iconName === 'string' ? payload.iconName.trim() : '',
            accentHex: /^#[0-9a-fA-F]{6}$/.test((payload.accentHex || '').trim())
                ? payload.accentHex.trim()
                : '',
            sourceLabel: typeof payload.sourceLabel === 'string' ? payload.sourceLabel.trim() : '',
            playing: typeof payload.playing === 'boolean' ? payload.playing : undefined,
            positionMs: typeof payload.positionMs === 'number' ? Math.max(0, payload.positionMs) : undefined,
            durationMs: typeof payload.durationMs === 'number' ? Math.max(0, payload.durationMs) : undefined,
            updatedAtMs: typeof payload.updatedAtMs === 'number' && payload.updatedAtMs > 0
                ? payload.updatedAtMs
                : Date.now(),
            priority: Number.isFinite(payload.priority) ? Number(payload.priority) : undefined,
        };
        this._activities.set(appId, rec);

        if (hasTtl) {
            const tid = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ttlMs, () => {
                this._ttlTimers.delete(appId);
                if (this._activities.delete(appId))
                    this._emit();
                return GLib.SOURCE_REMOVE;
            });
            this._ttlTimers.set(appId, tid);
        }

        this._emit();
        return true;
    }

    UpsertActivityAsync(params, invocation) {
        const [appId, payloadJson] = params;
        let ok = false;
        try {
            const parsed = JSON.parse(payloadJson);
            ok = this.upsertActivity(appId, parsed, invocation.get_sender() || '');
        } catch (_e) {
            ok = false;
        }
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    }

    ClearActivityAsync(params, invocation) {
        const [appId] = params;
        this._cancelTtl(appId);
        const ok = this._activities.delete(appId);
        if (ok)
            this._emit();
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    }

    ListActivitiesAsync(_params, invocation) {
        const json = JSON.stringify(this.getActivities());
        invocation.return_value(new GLib.Variant('(s)', [json]));
    }

    sendDemoActivity() {
        return this.upsertActivity('liquid-shell-demo', {
            title: 'Liquid Shell · 灵动岛实时演示',
            subtitle: 'iOS 27 液态玻璃 · 低功耗事件驱动',
            lyric: '点击顶部胶囊原地展开，再次点击或按 Esc 收起',
            nextLyric: '支持 MPRIS 通用媒体与开放 Live Activity D-Bus',
            iconName: 'audio-x-generic-symbolic',
            accentHex: '#63D2FF',
            sourceLabel: 'Liquid Shell',
            playing: true,
            positionMs: 36000,
            durationMs: 180000,
            updatedAtMs: Date.now(),
            priority: 95,
            ttlMs: 10000,
        });
    }

    SendTestActivityAsync(_params, invocation) {
        const ok = this.sendDemoActivity();
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    }

    destroy() {
        this._running = false;
        for (const tid of this._ttlTimers.values())
            GLib.source_remove(tid);
        this._ttlTimers.clear();

        if (this._ownerSubId) {
            Gio.DBus.session.signal_unsubscribe(this._ownerSubId);
            this._ownerSubId = 0;
        }
        if (this._dbusImpl) {
            this._dbusImpl.unexport();
            this._dbusImpl = null;
        }
        if (this._dbusNameId) {
            Gio.bus_unown_name(this._dbusNameId);
            this._dbusNameId = 0;
        }
        this._activities.clear();
    }
}
