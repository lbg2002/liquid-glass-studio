export function formatMs(ms) {
    const totalSec = Math.max(0, Math.floor((ms || 0) / 1000));
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function shouldRelocateClock(config, hasActiveContent) {
    if (!config || config.islandEnabled === false)
        return false;
    const pos = config.islandPosition || 'center';
    if (pos !== 'center')
        return false;
    const mode = config.islandClockMode || 'auto';
    if (mode === 'always')
        return true;
    if (mode === 'auto')
        return Boolean(hasActiveContent);
    return false;
}

export function computePillGlowCss(accentHex, isDark = true) {
    const hex = typeof accentHex === 'string' ? accentHex.trim() : '';
    let r = 87;
    let g = 215;
    let b = 232;
    if (/^#[0-9a-fA-F]{6}$/.test(hex)) {
        r = parseInt(hex.slice(1, 3), 16);
        g = parseInt(hex.slice(3, 5), 16);
        b = parseInt(hex.slice(5, 7), 16);
    }
    const r2 = Math.min(255, Math.round(r * 0.65 + 75));
    const g2 = Math.min(255, Math.round(g * 0.65 + 75));
    const b2 = Math.min(255, Math.round(b * 0.65 + 95));
    const a1 = isDark ? '0.28' : '0.22';
    const a2 = isDark ? '0.18' : '0.14';
    const baseBg = isDark ? 'rgba(18, 22, 32, 0.72)' : 'rgba(246, 250, 255, 0.78)';
    return (
        `background-color: ${baseBg}; ` +
        `background-gradient-direction: horizontal; ` +
        `background-gradient-start: rgba(${r}, ${g}, ${b}, ${a1}); ` +
        `background-gradient-end: rgba(${r2}, ${g2}, ${b2}, ${a2}); ` +
        `border-color: rgba(${r}, ${g}, ${b}, 0.56);`
    );
}

export function normalizeAppRuleKey(raw) {
    if (typeof raw !== 'string')
        return '';
    return raw.trim().toLowerCase().replace(/\.desktop$/, '');
}

export function classifyNotificationApp(candidates = [], pinnedApps = [], mutedApps = []) {
    const tokens = new Set();
    for (const c of candidates) {
        const norm = normalizeAppRuleKey(c);
        if (!norm)
            continue;
        tokens.add(norm);
        if (norm.includes('.')) {
            const last = norm.split('.').pop();
            if (last && last.length >= 2)
                tokens.add(last);
        }
    }
    if (tokens.size === 0)
        return 'default';

    const matchesList = list => {
        for (const entry of list || []) {
            const key = normalizeAppRuleKey(entry);
            if (!key)
                continue;
            if (tokens.has(key))
                return true;
            if (key.includes('.')) {
                const last = key.split('.').pop();
                if (last && tokens.has(last))
                    return true;
            }
        }
        return false;
    };

    if (matchesList(mutedApps))
        return 'muted';
    if (matchesList(pinnedApps))
        return 'pinned';
    return 'default';
}

const BROWSER_LABELS = [
    ['msedge', 'Edge'],
    ['edge', 'Edge'],
    ['firefox', 'Firefox'],
    ['zen', 'Zen'],
    ['brave', 'Brave'],
    ['vivaldi', 'Vivaldi'],
    ['opera', 'Opera'],
    ['google-chrome', 'Chrome'],
    ['chrome', 'Chrome'],
    ['chromium', 'Chrome'],
    ['plasma-browser-integration', 'Browser'],
];

const WEB_MEDIA_SITES = [
    {
        siteName: '哔哩哔哩',
        accentHex: '#FB7299',
        hosts: ['bilibili.com', 'b23.tv'],
        titleRe: /\s*[-_]\s*哔哩哔哩.*$|_bilibili$/i,
    },
    {
        siteName: 'YouTube Music',
        accentHex: '#FF0033',
        hosts: ['music.youtube.com'],
        titleRe: /\s*-\s*YouTube Music$/i,
    },
    {
        siteName: 'YouTube',
        accentHex: '#FF0033',
        hosts: ['youtube.com', 'youtu.be'],
        titleRe: /\s*-\s*YouTube$/i,
    },
    {
        siteName: '网易云音乐',
        accentHex: '#E60026',
        hosts: ['music.163.com'],
        titleRe: /\s*-\s*(?:单曲|专辑|歌单)?\s*-?\s*网易云音乐$/i,
    },
    {
        siteName: 'QQ 音乐',
        accentHex: '#31C27C',
        hosts: ['y.qq.com'],
        titleRe: /\s*-\s*QQ音乐.*$/i,
    },
    {
        siteName: 'Spotify',
        accentHex: '#1DB954',
        hosts: ['open.spotify.com'],
        titleRe: /\s*-\s*Spotify$/i,
    },
    {
        siteName: 'Apple Music',
        accentHex: '#FA243C',
        hosts: ['music.apple.com'],
        titleRe: /\s*-\s*Apple Music$/i,
    },
    {
        siteName: '抖音',
        accentHex: '#FE2C55',
        hosts: ['douyin.com'],
        titleRe: /\s*-\s*抖音$/i,
    },
    {
        siteName: 'SoundCloud',
        accentHex: '#FF5500',
        hosts: ['soundcloud.com'],
        titleRe: /\s*-\s*SoundCloud$/i,
    },
    {
        siteName: 'Twitch',
        accentHex: '#9146FF',
        hosts: ['twitch.tv'],
        titleRe: /\s*-\s*Twitch$/i,
    },
];

function extractUrlHost(rawUrl) {
    if (typeof rawUrl !== 'string')
        return '';
    const trimmed = rawUrl.trim();
    if (!/^https?:\/\//i.test(trimmed))
        return '';
    const m = trimmed.match(/^https?:\/\/([^/:?#]+)/i);
    return m ? m[1].toLowerCase().replace(/^www\./, '') : '';
}

function detectBrowserLabel(busName, identity) {
    const combined = `${busName || ''} ${identity || ''}`.toLowerCase();
    for (const [needle, label] of BROWSER_LABELS) {
        if (combined.includes(needle))
            return label;
    }
    return '';
}

export function enrichBrowserMedia({busName = '', identity = '', title = '', subtitle = '', url = ''} = {}) {
    const browserLabel = detectBrowserLabel(busName, identity);
    const host = extractUrlHost(url);
    const isBrowser = Boolean(browserLabel || host);
    const origTitle = typeof title === 'string' ? title.trim() : '';
    const origSub = typeof subtitle === 'string' ? subtitle.trim() : '';

    if (!isBrowser) {
        return {
            matched: false,
            siteName: '',
            title: origTitle,
            subtitle: origSub,
            sourceLabel: identity || '',
            accentHex: '',
        };
    }

    let site = null;
    for (const entry of WEB_MEDIA_SITES) {
        const hostHit = host && entry.hosts.some(h => host === h || host.endsWith(`.${h}`));
        const titleHit = origTitle && entry.titleRe.test(origTitle);
        if (hostHit || titleHit) {
            site = entry;
            break;
        }
    }

    const label = browserLabel || 'Browser';
    if (site) {
        const cleaned = origTitle ? origTitle.replace(site.titleRe, '').trim() : '';
        return {
            matched: true,
            siteName: site.siteName,
            title: cleaned || origTitle,
            subtitle: origSub || site.siteName,
            sourceLabel: `${site.siteName} · ${label}`,
            accentHex: site.accentHex,
        };
    }

    return {
        matched: true,
        siteName: host || '',
        title: origTitle,
        subtitle: origSub || host || label,
        sourceLabel: host ? `${host} · ${label}` : label,
        accentHex: '',
    };
}

function matchMprisTarget(dbusItem, mprisList) {
    const target = (dbusItem.mprisBusName || dbusItem.appId || '').trim().toLowerCase();
    if (!target)
        return null;
    for (const mpris of mprisList) {
        const bus = (mpris.busName || '').toLowerCase();
        const suffix = bus.startsWith('org.mpris.mediaplayer2.')
            ? bus.slice('org.mpris.mediaplayer2.'.length)
            : bus;
        const base = suffix.split('.')[0];
        if (bus === target || suffix === target || base === target)
            return mpris;
    }
    return null;
}

export function mergeActivities(mprisActivities = [], dbusActivities = [], notifActivities = []) {
    const mprisList = mprisActivities.map(item => ({...item}));
    const standalone = [];

    for (const dbusItem of dbusActivities) {
        if (!dbusItem || (!dbusItem.title && !dbusItem.lyric && !dbusItem.body))
            continue;
        const matched = matchMprisTarget(dbusItem, mprisList);
        if (matched) {
            if (dbusItem.title)
                matched.title = dbusItem.title;
            if (dbusItem.subtitle)
                matched.subtitle = dbusItem.subtitle;
            if (dbusItem.body)
                matched.body = dbusItem.body;
            if (dbusItem.lyric)
                matched.lyric = dbusItem.lyric;
            if (dbusItem.nextLyric)
                matched.nextLyric = dbusItem.nextLyric;
            if (dbusItem.coverUri || dbusItem.coverPath) {
                matched.coverUri = dbusItem.coverUri || '';
                matched.coverPath = dbusItem.coverPath || '';
            }
            if (dbusItem.accentHex)
                matched.accentHex = dbusItem.accentHex;
            if (dbusItem.sourceLabel)
                matched.sourceLabel = dbusItem.sourceLabel;
            if (dbusItem.desktopEntry)
                matched.desktopEntry = dbusItem.desktopEntry;
            if (typeof dbusItem.playing === 'boolean')
                matched.playing = dbusItem.playing;
            if (typeof dbusItem.positionMs === 'number' && dbusItem.durationMs > 0) {
                matched.positionMs = dbusItem.positionMs;
                matched.durationMs = dbusItem.durationMs;
                matched.updatedAtMs = dbusItem.updatedAtMs || matched.updatedAtMs;
            }
            if (typeof dbusItem.priority === 'number')
                matched.priority = Math.max(matched.priority || 0, dbusItem.priority);
            if (typeof dbusItem.canSeek === 'boolean')
                matched.canSeek = dbusItem.canSeek;
            if (Array.isArray(dbusItem.actions) && dbusItem.actions.length > 0)
                matched.actions = dbusItem.actions;
            if (typeof dbusItem.progress === 'number')
                matched.progress = dbusItem.progress;
            matched.dbusEnhanced = true;
            matched.dbusAppId = dbusItem.appId;
        } else {
            standalone.push({
                id: `dbus:${dbusItem.appId}`,
                kind: dbusItem.kind || 'dbus',
                appId: dbusItem.appId,
                desktopEntry: dbusItem.desktopEntry || '',
                busName: '',
                title: dbusItem.title || '',
                subtitle: dbusItem.subtitle || '',
                body: dbusItem.body || '',
                lyric: dbusItem.lyric || '',
                nextLyric: dbusItem.nextLyric || '',
                coverUri: dbusItem.coverUri || '',
                coverPath: dbusItem.coverPath || '',
                iconName: dbusItem.iconName || 'applications-system-symbolic',
                accentHex: dbusItem.accentHex || '',
                sourceLabel: dbusItem.sourceLabel || dbusItem.appId || 'App',
                playing: Boolean(dbusItem.playing),
                positionMs: Math.max(0, Number(dbusItem.positionMs) || 0),
                durationMs: Math.max(0, Number(dbusItem.durationMs) || 0),
                progress: dbusItem.progress,
                actions: Array.isArray(dbusItem.actions) ? dbusItem.actions : [],
                updatedAtMs: Math.max(0, Number(dbusItem.updatedAtMs) || 0),
                priority: Number.isFinite(dbusItem.priority) ? dbusItem.priority : 70,
                canControl: false,
                canSeek: false,
                canDismiss: true,
            });
        }
    }

    const notifs = (notifActivities || []).map(item => ({...item}));
    const combined = [...mprisList, ...standalone, ...notifs]
        .filter(item => item.title || item.lyric || item.body);

    const scoreOf = item => {
        const pri = Number(item.priority) || 0;
        const freshBoost = pri >= 85 ? 2000 : 0;
        const playingBoost = item.playing ? 1000 : 0;
        return freshBoost + playingBoost + pri * 10;
    };

    combined.sort((a, b) => {
        const diff = scoreOf(b) - scoreOf(a);
        if (diff !== 0)
            return diff;
        return (b.updatedAtMs || 0) - (a.updatedAtMs || 0);
    });
    return combined;
}

export function selectPrimaryActivity(activities = [], preferredId = null) {
    if (!activities.length)
        return {current: null, list: [], index: -1};
    if (preferredId) {
        const idx = activities.findIndex(item => item.id === preferredId);
        if (idx >= 0)
            return {current: activities[idx], list: activities, index: idx};
    }
    return {current: activities[0], list: activities, index: 0};
}

export function pushToastId(toastIds = [], newId, maxItems = 3) {
    if (!newId)
        return [...toastIds];
    const limit = Math.max(1, Number(maxItems) || 3);
    const deduped = toastIds.filter(id => id && id !== newId);
    return [newId, ...deduped].slice(0, limit);
}

export function selectToastActivities(activities = [], toastIds = []) {
    if (!activities.length || !toastIds.length)
        return {cards: [], activeToastIds: []};
    const byId = new Map();
    for (const act of activities) {
        if (act?.id)
            byId.set(act.id, act);
    }
    const cards = [];
    const activeToastIds = [];
    for (const id of toastIds) {
        const match = byId.get(id);
        if (match) {
            cards.push(match);
            activeToastIds.push(id);
        }
    }
    return {cards, activeToastIds};
}
