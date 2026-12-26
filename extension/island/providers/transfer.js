import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {resolveDropHubScript} from '../../core/dropHubPath.js';

const NAME = 'io.github.lbg2002.LiquidTransfer';
const PATH = '/io/github/lbg2002/LiquidTransfer';
const clean = value => String(value ?? '').replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, '').slice(0, 100);

export function transferCard(data, privacy = false) {
    const asking = data.phase === 'ask';
    const active = ['waiting_accept', 'uploading', 'preparing'].includes(data.phase);
    const peer = privacy ? '附近设备' : clean(data.peer) || '附近设备';
    const file = privacy ? '文件' : clean(data.current_file);
    const count = Math.max(1, Number(data.file_count) || 1);
    const size = GLib.format_size(Math.max(0, Number(data.total_bytes) || 0));
    const done = data.phase === 'done';
    const received = done && data.incoming === true;
    const failed = ['error', 'cancelled', 'rejected'].includes(data.phase);
    const percent = done ? 100 : Math.min(99, Math.max(0, Math.floor(Number(data.percent) || 0)));
    const fraction = Math.min(.999, Math.max(0, Number(data.percent) / 100 || 0));
    let title = done ? (received ? '接收完成' : '发送完成') :
        ({error: '传输失败', cancelled: '传输已取消', rejected: '未接收'})[data.phase];
    let subtitle = privacy ? '' : clean(data.message);
    if (asking) {
        title = peer + ' 请求发送文件';
        subtitle = [file, privacy ? '' : clean(data.address)].filter(Boolean).join('  ·  ');
    } else if (active) {
        title = data.phase === 'waiting_accept' ? '等待 ' + peer + ' 确认' :
            (data.incoming ? '接收自 ' : '发送至 ') + peer;
        subtitle = file;
    } else if (received) {
        title = count > 1 ? '已接收 ' + count + ' 个文件' : '接收完成';
        subtitle = count === 1 ? file : (privacy ? '文件已保存' : '已保存至 ' + clean(data.day));
    }
    const iconName = failed ? 'dialog-warning-symbolic' : done ? 'object-select-symbolic' :
        data.incoming || asking ? 'folder-download-symbolic' : 'send-to-symbolic';
    const actions = asking ? [{id: 'reject', label: '拒绝'}, {id: 'accept', label: '接收'}] :
        active ? [{id: 'cancel', label: '取消'}] : [];
    if (received && !privacy)
        actions.push({id: 'open', label: '打开'}, {id: 'open-folder', label: '打开目录'});
    return {
        id: 'transfer:' + data.id, kind: 'progress', sourceLabel: '跨端流转',
        title: title || '跨端流转', subtitle, iconName, actions,
        transferTag: asking || active ? count + ' 项 · ' + size : received ? size : '',
        transferPercent: active || done ? percent + '%' : '',
        transferTone: failed ? 'warning' : done ? 'done' : 'live',
        accentHex: done ? '#59DFA7' : '#55DCC9',
        priority: asking ? 99 : active ? 86 : 65, updatedAtMs: Date.now(),
        progress: active ? fraction : done ? 1 : undefined,
    };
}

export class TransferProvider {
    constructor(changed, toast, locked) {
        this.changed = changed;
        this.toast = toast;
        this.locked = locked;
        this.rows = new Map();
    }

    start(extensionPath) {
        if (this.watch)
            return;
        this.owner = Gio.bus_own_name_on_connection(Gio.DBus.session, NAME + '.Island',
            Gio.BusNameOwnerFlags.NONE, null, null);
        this.watch = Gio.bus_watch_name_on_connection(Gio.DBus.session, NAME, Gio.BusNameWatcherFlags.NONE,
            (_bus, _name, owner) => this.connect(owner), () => this.clear());
        try {
            this.sleepSignal = Gio.DBus.system.signal_subscribe('org.freedesktop.login1',
                'org.freedesktop.login1.Manager', 'PrepareForSleep', '/org/freedesktop/login1',
                null, Gio.DBusSignalFlags.NONE, (_bus, _sender, _path, _iface, _name, params) => {
                    if (this.service && !params.deepUnpack()[0])
                        Gio.DBus.session.call(this.service, PATH, NAME, 'Resume', null, null,
                            Gio.DBusCallFlags.NO_AUTO_START, 2000, null, null);
                });
        } catch (_) { /* Session-only systems still receive netlink changes. */ }
        const config = GLib.build_filenamev([GLib.get_user_config_dir(), 'liquid-glass-studio', 'transfer', 'settings.json']);
        if (!GLib.file_test(config, GLib.FileTest.IS_REGULAR))
            return;
        const hub = resolveDropHubScript(extensionPath);
        if (!hub)
            return;
        const helper = GLib.build_filenamev([GLib.path_get_dirname(hub), 'transfer_service.py']);
        if (GLib.file_test(helper, GLib.FileTest.IS_REGULAR)) {
            try {
                Gio.Subprocess.new(['/usr/bin/python3', '-I', '-B', helper], Gio.SubprocessFlags.NONE);
            } catch (e) {
                console.warn('Cross-device startup failed', e.message);
            }
        }
    }

    connect(owner) {
        this.clear();
        this.service = owner;
        const newer = new Set();
        this.subscription = Gio.DBus.session.signal_subscribe(owner, NAME, 'Changed', PATH, null,
            Gio.DBusSignalFlags.NONE, (_bus, sender, _path, _iface, _name, params) => {
                if (sender !== this.service)
                    return;
                try {
                    const v = JSON.parse(params.deepUnpack()[0]);
                    if (this.loading)
                        newer.add(v.id);
                    this.update(v);
                } catch (_) {}
            });
        this.loading = true;
        Gio.DBus.session.call(owner, PATH, NAME, 'Snapshot', null, null, Gio.DBusCallFlags.NONE, 2000, null,
            (bus, result) => {
                if (this.service !== owner)
                    return;
                this.loading = false;
                try {
                    const snapshot = JSON.parse(bus.call_finish(result).deepUnpack()[0]);
                    for (const v of snapshot.cards) {
                        if (!newer.has(v.id))
                            this.update(v, true);
                    }
                } catch (_) {}
                newer.clear();
            });
    }

    update(v, replay = false) {
        if (!/^[a-f0-9]{48}$/.test(v.id))
            return;
        if (v.phase === 'remove')
            this.rows.delete(v.id);
        else
            this.rows.set(v.id, v);
        this.changed();
        if (this.locked()) {
            if (v.phase === 'ask')
                this.respond(v.id, 'reject');
            return;
        }
        if (v.phase === 'ask' || (!replay && ['done', 'error', 'rejected', 'cancelled'].includes(v.phase)))
            this.toast(transferCard(v, true));
    }

    cards(privacy) {
        return this.locked() ? [] : [...this.rows.values()].map(v => transferCard(v, privacy));
    }

    respond(id, action) {
        if (!this.service || !this.rows.has(id) || (this.locked() && action !== 'reject'))
            return;
        Gio.DBus.session.call(this.service, PATH, NAME, 'Respond',
            new GLib.Variant('(ss)', [id, action]), null, Gio.DBusCallFlags.NONE, 2000, null, null);
    }

    clear() {
        if (this.subscription)
            Gio.DBus.session.signal_unsubscribe(this.subscription);
        this.subscription = this.service = null;
        this.rows.clear();
        this.changed();
    }

    destroy() {
        if (!this.watch)
            return;
        if (this.sleepSignal)
            Gio.DBus.system.signal_unsubscribe(this.sleepSignal);
        this.sleepSignal = 0;
        Gio.bus_unwatch_name(this.watch);
        Gio.bus_unown_name(this.owner);
        this.watch = this.owner = 0;
        this.clear();
    }
}
