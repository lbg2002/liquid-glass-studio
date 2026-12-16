import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {enrichBrowserMedia} from '../islandLogic.js';
import {updateMedia,permits,InitialMediaProperties,updateRoot} from '../bridge/media.js';

const monotonicMs=()=>GLib.get_monotonic_time()/1000;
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
        this._sleepSubId=0;
        this._epoch=0;this._pending=new Map();
    }

    start() {
        if (this._running)
            return;
        this._running = true;
        const epoch=++this._epoch;
        // CLOCK_MONOTONIC may exclude suspend time; query authoritative
        // position once on resume rather than extrapolating across sleep.
        try{
            this._sleepSubId=Gio.DBus.system.signal_subscribe(
                'org.freedesktop.login1','org.freedesktop.login1.Manager','PrepareForSleep',
                '/org/freedesktop/login1',null,Gio.DBusSignalFlags.NONE,
                (_b,_s,_p,_i,_sig,params)=>{
                    if(!this._running||epoch!==this._epoch||params.deepUnpack()[0])return;
                    for(const rec of this._players.values())this._queryPosition(rec);
                });
        }catch{this._sleepSubId=0;}

        this._nameOwnerSubId = Gio.DBus.session.signal_subscribe(
            'org.freedesktop.DBus',
            'org.freedesktop.DBus',
            'NameOwnerChanged',
            '/org/freedesktop/DBus',
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running||epoch!==this._epoch)
                    return;
                const [name, oldOwner, newOwner] = params.deepUnpack();
                if (!name?.startsWith(MPRIS_PREFIX))
                    return;
                this._pending.delete(name);
                if (oldOwner)this._removePlayer(name);
                if (newOwner)this._addPlayer(name,newOwner);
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
                if (!this._running||epoch!==this._epoch)
                    return;
                try {
                    const reply = conn.call_finish(res);
                    const [names] = reply.deepUnpack();
                    for (const name of names) {
                        if (name.startsWith(MPRIS_PREFIX))
                            this._resolvePlayer(name);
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
                    owner: rec.owner,
                    canSeek: permits(rec,'Seek',rec.owner,rec.trackId),
                    canPlayPause: permits(rec,'PlayPause',rec.owner),
                    canNext: permits(rec,'Next',rec.owner),
                    canPrevious: permits(rec,'Previous',rec.owner),
                    canRaise: rec.canRaise,
                    album: rec.album,
                    rate: rec.rate,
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
                    positionAnchorMs: rec.positionAnchorMs,
                    priority: rec.playing ? 50 : 10,
                    canControl: rec.canControl===true,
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
            this._onChanged?.();
    }

    _resolvePlayer(busName){
        if(!this._running||this._players.has(busName)||this._pending.has(busName))return;
        const token={};this._pending.set(busName,token);
        Gio.DBus.session.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',new GLib.Variant('(s)',[busName]),null,Gio.DBusCallFlags.NO_AUTO_START,1000,null,(conn,res)=>{
            if(!this._running||this._pending.get(busName)!==token)return;
            this._pending.delete(busName);
            try{const [owner]=conn.call_finish(res).deepUnpack();this._addPlayer(busName,owner);}catch{}
        });
    }

    _addPlayer(busName,owner) {
        if(typeof owner!=='string'||!owner.startsWith(':'))return;
        if (this._players.has(busName))
            return;

        const rec = {
            busName,owner,
            identity: '',
            desktopEntry: '',
            trackId: '',
            canSeek:false,canControl:false,canPlay:false,canPause:false,canNext:false,canPrevious:false,canRaise:false,
            rate:1,album:'',queryPending:false,queryAgain:false,revision:0,initialPlayer:new InitialMediaProperties(),initialRoot:new InitialMediaProperties(true),cancellable:new Gio.Cancellable(),
            title: '',
            artist: '',
            artUrl: '',
            url: '',
            playing: false,
            positionMs: 0,
            durationMs: 0,
            updatedAtMs: Date.now(),positionAnchorMs:monotonicMs(),
            propSubId: 0,
            seekSubId: 0,
        };

        rec.propSubId = Gio.DBus.session.signal_subscribe(
            owner,
            DBUS_PROPS_IFACE,
            'PropertiesChanged',
            MPRIS_PATH,
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running || this._players.get(busName)!==rec || _sender!==rec.owner)
                    return;
                const [ifaceName, changed, invalidated=[]] = params.recursiveUnpack();
                if (ifaceName === MPRIS_PLAYER_IFACE) {
                    rec.revision++;rec.initialPlayer.note(changed,invalidated);
                    if(['Metadata','PlaybackStatus','Rate','Position'].some(k=>Object.hasOwn(changed,k)||invalidated.includes(k)))rec.positionSequence=(rec.positionSequence??0)+1;
                    const result=updateMedia(rec,changed,invalidated,monotonicMs(),Date.now());
                    if(result.refresh)this._queryPosition(rec);
                    this._emit();
                } else if (ifaceName === MPRIS_ROOT_IFACE) {
                    rec.initialRoot.note(changed,invalidated);
                    updateRoot(rec,changed,invalidated);this._emit();
                }
            },
        );

        rec.seekSubId = Gio.DBus.session.signal_subscribe(
            owner,
            MPRIS_PLAYER_IFACE,
            'Seeked',
            MPRIS_PATH,
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running || this._players.get(busName)!==rec || _sender!==rec.owner)
                    return;
                const [posUsec] = params.deepUnpack();
                rec.initialPlayer.note({Position:posUsec});
                rec.positionSequence = (rec.positionSequence || 0) + 1;
                rec.positionMs = Math.max(0, Math.round(Number(posUsec || 0) / 1000));
                rec.updatedAtMs = Date.now();
                 rec.positionAnchorMs=monotonicMs();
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
        rec.cancellable.cancel();
        if (rec.propSubId)
            Gio.DBus.session.signal_unsubscribe(rec.propSubId);
        if (rec.seekSubId)
            Gio.DBus.session.signal_unsubscribe(rec.seekSubId);
        this._players.delete(busName);
        this._emit();
    }

    _fetchInitialProps(rec) {
        Gio.DBus.session.call(
            rec.owner,
            MPRIS_PATH,
            DBUS_PROPS_IFACE,
            'GetAll',
            new GLib.Variant('(s)', [MPRIS_ROOT_IFACE]),
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1200,
            rec.cancellable,
            (conn, res) => {
                if (!this._running || this._players.get(rec.busName)!==rec)
                    return;
                try {
                    const [props] = conn.call_finish(res).recursiveUnpack();
                    updateRoot(rec,rec.initialRoot.merge(props));
                    this._emit();
                } catch (_e) {
                    // ignore optional root metadata failure
                }
            },
        );

        Gio.DBus.session.call(
            rec.owner,
            MPRIS_PATH,
            DBUS_PROPS_IFACE,
            'GetAll',
            new GLib.Variant('(s)', [MPRIS_PLAYER_IFACE]),
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1200,
            rec.cancellable,
            (conn, res) => {
                if (!this._running || this._players.get(rec.busName)!==rec)
                    return;
                try {
                    const [props] = conn.call_finish(res).recursiveUnpack();
                    const result=updateMedia(rec,rec.initialPlayer.merge(props),[],monotonicMs(),Date.now());
                    if(result.refresh)this._queryPosition(rec);
                    this._emit();
                } catch (_e) {
                    // ignore
                }
            },
        );
    }

    _queryPosition(rec) {
        if(rec.queryPending){rec.queryAgain=true;rec.positionSequence=(rec.positionSequence??0)+1;return;}
        rec.queryPending=true;
        const sequence = rec.positionSequence = (rec.positionSequence || 0) + 1;
        const track = rec.trackId;
        Gio.DBus.session.call(
            rec.owner,
            MPRIS_PATH,
            DBUS_PROPS_IFACE,
            'Get',
            new GLib.Variant('(ss)', [MPRIS_PLAYER_IFACE, 'Position']),
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            1000,
            rec.cancellable,
            (conn, res) => {
                if (!this._running || this._players.get(rec.busName)!==rec)
                    return;
                rec.queryPending=false;
                try {
                    if (sequence !== rec.positionSequence || track !== rec.trackId) return;
                    const [val] = conn.call_finish(res).deepUnpack();
                    const usec = val?.deepUnpack ? val.deepUnpack() : val;
                    rec.positionMs = Math.max(0, Math.round(Number(usec || 0) / 1000));
                    rec.updatedAtMs = Date.now();
                 rec.positionAnchorMs=monotonicMs();
                } catch (_e) {
                    // Some players omit Position
                } finally {
                    if(rec.queryAgain){rec.queryAgain=false;this._queryPosition(rec);}
                    this._emit();
                }
            },
        );
    }

    refreshPosition(busName) {
        const rec = this._players.get(busName);
        if (rec)
            this._queryPosition(rec);
    }

    _callMethod(rec, iface, method, params=null) {
        if(!this._running||this._players.get(rec.busName)!==rec)return false;
        Gio.DBus.session.call(rec.owner,MPRIS_PATH,iface,method,params,null,Gio.DBusCallFlags.NO_AUTO_START,1500,rec.cancellable,
            (conn,res)=>{try{conn.call_finish(res);}catch{}});
        return true;
    }

    seekTo(busName,targetMs,owner,track) {
        const rec=this._players.get(busName);
        if(!permits(rec,'SetPosition',owner,track)||!Number.isFinite(targetMs)||rec.durationMs<=0)return false;
        const clampedMs=Math.max(0,Math.min(rec.durationMs,Math.round(targetMs)));
        // Don't optimistically alter source state; wait for Seeked or next query.
        rec.positionSequence=(rec.positionSequence||0)+1;
        return this._callMethod(rec,MPRIS_PLAYER_IFACE,'SetPosition',new GLib.Variant('(ox)',[track,clampedMs*1000]));
    }
    playPause(busName,owner){const rec=this._players.get(busName);return permits(rec,'PlayPause',owner)&&this._callMethod(rec,MPRIS_PLAYER_IFACE,'PlayPause');}
    next(busName,owner){const rec=this._players.get(busName);return permits(rec,'Next',owner)&&this._callMethod(rec,MPRIS_PLAYER_IFACE,'Next');}
    previous(busName,owner){const rec=this._players.get(busName);return permits(rec,'Previous',owner)&&this._callMethod(rec,MPRIS_PLAYER_IFACE,'Previous');}
    raise(busName,owner){const rec=this._players.get(busName);return permits(rec,'Raise',owner)&&this._callMethod(rec,MPRIS_ROOT_IFACE,'Raise');}

    destroy() {
        this._running = false;
        this._epoch++;this._pending.clear();
        if(this._sleepSubId){try{Gio.DBus.system.signal_unsubscribe(this._sleepSubId);}catch{}this._sleepSubId=0;}
        if (this._nameOwnerSubId) {
            Gio.DBus.session.signal_unsubscribe(this._nameOwnerSubId);
            this._nameOwnerSubId = 0;
        }
        for (const rec of this._players.values()) {
            rec.cancellable.cancel();
            if (rec.propSubId)
                Gio.DBus.session.signal_unsubscribe(rec.propSubId);
            if (rec.seekSubId)
                Gio.DBus.session.signal_unsubscribe(rec.seekSubId);
        }
        this._players.clear();
    }
}
