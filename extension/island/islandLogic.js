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
