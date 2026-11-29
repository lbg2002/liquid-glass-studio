import Gio from 'gi://Gio';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const CHROME_PWA_RE = /^chrome-[a-z0-9]+-default\.desktop$/i;

const ALIAS_MAP = new Map([
    ['chromium', ['google-chrome', 'com.google.chrome', 'microsoft-edge', 'chromium']],
    ['chrome', ['google-chrome', 'com.google.chrome']],
    ['msedge', ['microsoft-edge']],
    ['firefox', ['firefox', 'org.mozilla.firefox']],
    ['vlc', ['vlc', 'org.videolan.vlc']],
    ['sodam', ['sodam']],
    ['qqmusic', ['qqmusic']],
]);

function normKey(raw) {
    if (typeof raw !== 'string')
        return '';
    return raw.trim().toLowerCase().replace(/\.desktop$/, '');
}

export class AppCatalog {
    constructor() {
        this._running = false;
        this._dirty = true;
        this._byKey = new Map();
        this._appCount = 0;
        this._installedSigId = 0;
        this._appSystem = null;
    }

    start() {
        if (this._running)
            return;
        this._running = true;
        this._dirty = true;
        try {
            this._appSystem = Shell.AppSystem.get_default();
            if (this._appSystem) {
                this._installedSigId = this._appSystem.connect('installed-changed', () => {
                    this._dirty = true;
                });
            }
        } catch (_e) {
            this._appSystem = null;
        }
        this._ensureFresh();
    }

    get size() {
        this._ensureFresh();
        return this._appCount;
    }

    _ensureFresh() {
        if (this._running && this._dirty)
            this._rebuild();
    }

    _rebuild() {
        this._dirty = false;
        const primary = new Map();
        const fallback = new Map();
        const seenDesktop = new Set();

        let infos = [];
        try {
            infos = Gio.AppInfo.get_all();
        } catch (_e) {
            infos = [];
        }

        const indexKey = (targetMap, key, entry) => {
            const k = normKey(key);
            if (!k || k.length < 2)
                return;
            if (!targetMap.has(k))
                targetMap.set(k, entry);
        };

        for (const info of infos) {
            try {
                if (!info?.should_show?.())
                    continue;
                const desktopId = info.get_id?.() || '';
                if (!desktopId || desktopId.endsWith('.bak'))
                    continue;

                const lowerId = desktopId.toLowerCase();
                const isPwa = CHROME_PWA_RE.test(lowerId);
                const stem = lowerId.replace(/\.desktop$/, '');
                const name = (info.get_display_name?.() || info.get_name?.() || stem).trim();
                const gicon = info.get_icon?.() || null;
                const wmClass = typeof info.get_startup_wm_class === 'function'
                    ? (info.get_startup_wm_class() || '')
                    : '';
                const exeRaw = info.get_executable?.() || '';
                const exeBase = exeRaw ? exeRaw.split('/').pop() : '';

                const entry = {
                    desktopId,
                    name,
                    gicon,
                    appInfo: info,
                };
                if (!seenDesktop.has(desktopId))
                    seenDesktop.add(desktopId);

                const dest = isPwa ? fallback : primary;
                indexKey(dest, desktopId, entry);
                indexKey(dest, stem, entry);
                if (stem.includes('.')) {
                    const last = stem.split('.').pop();
                    if (last && !['app', 'desktop', 'client'].includes(last))
                        indexKey(dest, last, entry);
                }
                if (wmClass)
                    indexKey(dest, wmClass, entry);
                if (exeBase && !['sh', 'bash', 'env', 'python3', 'python', 'gjs'].includes(exeBase.toLowerCase()))
                    indexKey(dest, exeBase, entry);
            } catch (_e) {
                // ignore malformed desktop entry
            }
        }

        const combined = new Map(fallback);
        for (const [k, v] of primary.entries())
            combined.set(k, v);

        this._byKey = combined;
        this._appCount = seenDesktop.size;
    }

    _collectCandidates(hints = {}) {
        const list = [];
        const push = raw => {
            const k = normKey(raw);
            if (!k)
                return;
            list.push(k);
            if (k.includes('.')) {
                const last = k.split('.').pop();
                if (last && last.length >= 2)
                    list.push(last);
            }
            const aliases = ALIAS_MAP.get(k);
            if (aliases) {
                for (const alias of aliases)
                    list.push(alias);
            }
        };

        push(hints.desktopEntry);
        push(hints.dbusAppId);
        push(hints.appId);
        if (typeof hints.busName === 'string' && hints.busName.startsWith('org.mpris.MediaPlayer2.')) {
            const suffix = hints.busName.slice('org.mpris.MediaPlayer2.'.length);
            const cleaned = suffix.replace(/\.instance\d+$/i, '');
            push(suffix);
            push(cleaned);
            const base = cleaned.split('.')[0];
            if (base)
                push(base);
        }
        push(hints.identity);
        return [...new Set(list)];
    }

    resolve(hints = {}) {
        if (!this._running)
            return null;
        this._ensureFresh();
        const candidates = this._collectCandidates(hints);
        for (const key of candidates) {
            const hit = this._byKey.get(key);
            if (hit)
                return hit;
        }
        return null;
    }

    launchOrActivate(hints = {}) {
        const entry = this.resolve(hints);
        if (!entry)
            return false;
        try {
            const appSys = this._appSystem || Shell.AppSystem.get_default();
            const shellApp = appSys?.lookup_app?.(entry.desktopId);
            if (shellApp) {
                const wins = shellApp.get_windows?.() ?? [];
                if (wins.length > 0) {
                    Main.activateWindow(wins[0]);
                    return true;
                }
                shellApp.activate();
                return true;
            }
            if (entry.appInfo?.launch) {
                entry.appInfo.launch([], null);
                return true;
            }
        } catch (_e) {
            // ignore launch error on headless or restricted environments
        }
        return false;
    }

    destroy() {
        this._running = false;
        if (this._appSystem && this._installedSigId) {
            try {
                this._appSystem.disconnect(this._installedSigId);
            } catch (_e) {
                // ignore
            }
        }
        this._installedSigId = 0;
        this._appSystem = null;
        this._byKey.clear();
        this._appCount = 0;
        this._dirty = true;
    }
}
