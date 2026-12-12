import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {enrichBrowserMedia} from '../islandLogic.js';

const MPRIS_PREFIX = 'org.mpris.MediaPlayer2.';
const MPRIS_PATH = '/org/mpris/MediaPlayer2';
const MPRIS_ROOT_IFACE = 'org.mpris.MediaPlayer2';
const MPRIS_PLAYER_IFACE = 'org.mpris.MediaPlayer2.Player';
const DBUS_PROPS_IFACE = 'org.freedesktop.DBus.Properties';

export class MprisProvider {
    constructor(onChanged) {
        this._onChanged = onChanged;
        this._running = false;
        this._players = new Map(); // busName -> record
        this._nameOwnerSubId = 0;
    }

    start() {
        if (this._running)
            return;
        this._running = true;

        this._nameOwnerSubId = Gio.DBus.session.signal_subscribe(
            'org.freedesktop.DBus',
            'org.freedesktop.DBus',
            'NameOwnerChanged',
            '/org/freedesktop/DBus',
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running)
                    return;
                const [name, oldOwner, newOwner] = params.deepUnpack();
                if (!name?.startsWith(MPRIS_PREFIX))
                    return;
                if (oldOwner)
                    this._removePlayer(name);
                if (newOwner)
                    this._addPlayer(name);
            },
        );

        Gio.DBus.session.call(
            'org.freedesktop.DBus',
            '/org/freedesktop/DBus',
            'org.freedesktop.DBus',
            'ListNames',
            null,
            null,
            Gio.DBusCallFlags.NONE,
            1500,
            null,
            (conn, res) => {
                if (!this._running)
                    return;
                try {
                    const reply = conn.call_finish(res);
                    const [names] = reply.deepUnpack();
                    for (const name of names) {
                        if (name.startsWith(MPRIS_PREFIX))
                            this._addPlayer(name);
                    }
                } catch (_e) {
                    // ignore D-Bus discovery error
                }
            },
        );
    }

    getActivities() {
        return Array.from(this._players.values())
            .filter(rec => rec.title)
            .map(rec => {
                const web = enrichBrowserMedia({
                    busName: rec.busName,
                    identity: rec.identity,
                    title: rec.title,
                    subtitle: rec.artist,
                    url: rec.url,
                });
                const fallbackSource = rec.identity || this._friendlyName(rec.busName);
                return {
                    id: `mpris:${rec.busName}`,
                    kind: 'mpris',
                    busName: rec.busName,
                    appId: rec.busName.slice(MPRIS_PREFIX.length),
                    desktopEntry: rec.desktopEntry,
                    trackId: rec.trackId,
                    canSeek: rec.canSeek,
                    title: web.matched ? (web.title || rec.title) : rec.title,
                    subtitle: web.matched ? (web.subtitle || rec.artist) : rec.artist,
                    lyric: '',
                    nextLyric: '',
                    coverUri: rec.artUrl,
                    coverPath: '',
                    iconName: 'audio-x-generic-symbolic',
                    accentHex: web.matched ? (web.accentHex || '') : '',
                    sourceLabel: web.matched ? (web.sourceLabel || fallbackSource) : fallbackSource,
                    webMediaSite: web.matched ? (web.siteName || '') : '',
                    playing: rec.playing,
                    positionMs: rec.positionMs,
                    durationMs: rec.durationMs,
                    updatedAtMs: rec.updatedAtMs,
                    priority: rec.playing ? 50 : 10,
                    canControl: true,
                };
            });
    }

    _friendlyName(busName) {
        const suffix = busName.slice(MPRIS_PREFIX.length).split('.')[0];
        if (!suffix)
            return 'Media';
        if (suffix.toLowerCase() === 'sodam')
            return '流光音乐';
        return suffix.charAt(0).toUpperCase() + suffix.slice(1);
    }

    _emit() {
        if (this._running)
            this._onChanged?.(this.getActivities());
    }

    _addPlayer(busName) {
        if (this._players.has(busName))
            return;

        const rec = {
            busName,
            identity: '',
            desktopEntry: '',
            trackId: '',
            canSeek: true,
            title: '',
            artist: '',
            artUrl: '',
            url: '',
            playing: false,
            positionMs: 0,
            durationMs: 0,
            updatedAtMs: Date.now(),
            propSubId: 0,
            seekSubId: 0,
        };

        rec.propSubId = Gio.DBus.session.signal_subscribe(
            busName,
            DBUS_PROPS_IFACE,
            'PropertiesChanged',
            MPRIS_PATH,
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running || !this._players.has(busName))
                    return;
                const [ifaceName, changed] = params.recursiveUnpack();
                if (ifaceName === MPRIS_PLAYER_IFACE) {
                    this._applyChangedProps(rec, changed);
                    this._queryPosition(rec);
                } else if (ifaceName === MPRIS_ROOT_IFACE) {
                    let dirty = false;
                    if (typeof changed.Identity === 'string') {
                        rec.identity = changed.Identity;
                        dirty = true;
                    }
                    if (typeof changed.DesktopEntry === 'string') {
                        rec.desktopEntry = changed.DesktopEntry;
                        dirty = true;
                    }
                    if (dirty)
                        this._emit();
                }
            },
        );

        rec.seekSubId = Gio.DBus.session.signal_subscribe(
            busName,
            MPRIS_PLAYER_IFACE,
            'Seeked',
            MPRIS_PATH,
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running || !this._players.has(busName))
                    return;
                const [posUsec] = params.deepUnpack();
                rec.positionSequence = (rec.positionSequence || 0) + 1;
                rec.positionMs = Math.max(0, Math.round(Number(posUsec || 0) / 1000));
                rec.updatedAtMs = Date.now();
                this._emit();
            },
        );

        this._players.set(busName, rec);
        this._fetchInitialProps(rec);
    }

    _removePlayer(busName) {
        const rec = this._players.get(busName);
        if (!rec)
            return;
        if (rec.propSubId)
            Gio.DBus.session.signal_unsubscribe(rec.propSubId);
        if (rec.seekSubId)
            Gio.DBus.session.signal_unsubscribe(rec.seekSubId);
        this._players.delete(busName);
        this._emit();
    }

    _fetchInitialProps(rec) {
        Gio.DBus.session.call(
            rec.busName,
            MPRIS_PATH,
            DBUS_PROPS_IFACE,
            'GetAll',
            new GLib.Variant('(s)', [MPRIS_ROOT_IFACE]),
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1200,
            null,
            (conn, res) => {
                if (!this._running || this._players.get(rec.busName)!==rec)
                    return;
                try {
                    const [props] = conn.call_finish(res).recursiveUnpack();
                    if (typeof props.Identity === 'string')
                        rec.identity = props.Identity;
                    if (typeof props.DesktopEntry === 'string')
                        rec.desktopEntry = props.DesktopEntry;
                } catch (_e) {
                    // ignore optional root metadata failure
                }
            },
        );

        Gio.DBus.session.call(
            rec.busName,
            MPRIS_PATH,
            DBUS_PROPS_IFACE,
            'GetAll',
            new GLib.Variant('(s)', [MPRIS_PLAYER_IFACE]),
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1200,
            null,
            (conn, res) => {
                if (!this._running || this._players.get(rec.busName)!==rec)
                    return;
                try {
                    const [props] = conn.call_finish(res).recursiveUnpack();
                    this._applyChangedProps(rec, props);
                    if (typeof props.Position === 'number') {
                        rec.positionMs = Math.max(0, Math.round(props.Position / 1000));
                        rec.updatedAtMs = Date.now();
                    }
                    this._emit();
                } catch (_e) {
                    // ignore
                }
            },
        );
    }

    _queryPosition(rec) {
        const sequence = rec.positionSequence = (rec.positionSequence || 0) + 1;
        const track = rec.trackId;
        Gio.DBus.session.call(
            rec.busName,
            MPRIS_PATH,
            DBUS_PROPS_IFACE,
            'Get',
            new GLib.Variant('(ss)', [MPRIS_PLAYER_IFACE, 'Position']),
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1000,
            null,
            (conn, res) => {
                if (!this._running || this._players.get(rec.busName)!==rec)
                    return;
                try {
                    if (sequence !== rec.positionSequence || track !== rec.trackId) return;
                    const [val] = conn.call_finish(res).deepUnpack();
                    const usec = val?.deepUnpack ? val.deepUnpack() : val;
                    rec.positionMs = Math.max(0, Math.round(Number(usec || 0) / 1000));
                    rec.updatedAtMs = Date.now();
                } catch (_e) {
                    // Some players omit Position
                }
                this._emit();
            },
        );
    }

    refreshPosition(busName) {
        const rec = this._players.get(busName);
        if (rec)
            this._queryPosition(rec);
    }

    _applyChangedProps(rec, props) {
        if (!props || typeof props !== 'object')
            return;
        if (typeof props.PlaybackStatus === 'string')
            rec.playing = props.PlaybackStatus === 'Playing';
        if (typeof props.CanSeek === 'boolean')
            rec.canSeek = props.CanSeek;
        if (props.Metadata && typeof props.Metadata === 'object') {
            const md = props.Metadata;
            const title = typeof md['xesam:title'] === 'string' ? md['xesam:title'].trim() : '';
            const artistRaw = md['xesam:artist'];
            const artist = Array.isArray(artistRaw)
                ? artistRaw.filter(Boolean).join(' / ')
                : (typeof artistRaw === 'string' ? artistRaw : '');
            const artUrl = typeof md['mpris:artUrl'] === 'string' ? md['mpris:artUrl'].trim() : '';
            const url = typeof md['xesam:url'] === 'string' ? md['xesam:url'].trim() : '';
            const lenUsec = Number(md['mpris:length'] || 0);
            const trackIdRaw = md['mpris:trackid'];
            const trackId = typeof trackIdRaw === 'string' ? trackIdRaw.trim() : '';
            rec.title = title;
            rec.artist = artist;
            rec.artUrl = artUrl;
            rec.url = url;
            rec.trackId = trackId;
            rec.durationMs = lenUsec > 0 ? Math.round(lenUsec / 1000) : 0;
        }
        rec.updatedAtMs = Date.now();
    }

    _callMethod(busName, iface, method, params = null) {
        if (!busName)
            return;
        Gio.DBus.session.call(
            busName,
            MPRIS_PATH,
            iface,
            method,
            params,
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1500,
            null,
            (conn, res) => {
                try {
                    conn.call_finish(res);
                } catch (_e) {
                    // ignore transient D-Bus player errors
                }
            },
        );
    }

    seekTo(busName, targetMs) {
        const rec = this._players.get(busName);
        if (!rec)
            return;
        const clampedMs = Math.max(0, Math.min(rec.durationMs || targetMs, Math.round(targetMs)));
        let curMs = rec.positionMs || 0;
        if (rec.playing && rec.updatedAtMs > 0)
            curMs += Math.max(0, Date.now() - rec.updatedAtMs);

        rec.positionSequence = (rec.positionSequence || 0) + 1;
        rec.positionMs = clampedMs;
        rec.updatedAtMs = Date.now();
        this._emit();

        if (rec.trackId && rec.trackId.startsWith('/')) {
            this._callMethod(
                busName,
                MPRIS_PLAYER_IFACE,
                'SetPosition',
                new GLib.Variant('(ox)', [rec.trackId, Math.round(clampedMs * 1000)]),
            );
        } else {
            const deltaUsec = Math.round((clampedMs - curMs) * 1000);
            this._callMethod(
                busName,
                MPRIS_PLAYER_IFACE,
                'Seek',
                new GLib.Variant('(x)', [deltaUsec]),
            );
        }
    }

    playPause(busName) {
        this._callMethod(busName, MPRIS_PLAYER_IFACE, 'PlayPause');
    }

    next(busName) {
        this._callMethod(busName, MPRIS_PLAYER_IFACE, 'Next');
    }

    previous(busName) {
        this._callMethod(busName, MPRIS_PLAYER_IFACE, 'Previous');
    }

    raise(busName) {
        this._callMethod(busName, MPRIS_ROOT_IFACE, 'Raise');
    }

    destroy() {
        this._running = false;
        if (this._nameOwnerSubId) {
            Gio.DBus.session.signal_unsubscribe(this._nameOwnerSubId);
            this._nameOwnerSubId = 0;
        }
        for (const rec of this._players.values()) {
            if (rec.propSubId)
                Gio.DBus.session.signal_unsubscribe(rec.propSubId);
            if (rec.seekSubId)
                Gio.DBus.session.signal_unsubscribe(rec.seekSubId);
        }
        this._players.clear();
    }
}
