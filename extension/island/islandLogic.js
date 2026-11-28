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

export function mergeActivities(mprisActivities = [], dbusActivities = []) {
    const mprisList = mprisActivities.map(item => ({...item}));
    const standalone = [];

    for (const dbusItem of dbusActivities) {
        if (!dbusItem || (!dbusItem.title && !dbusItem.lyric))
            continue;
        const matched = matchMprisTarget(dbusItem, mprisList);
        if (matched) {
            if (dbusItem.title)
                matched.title = dbusItem.title;
            if (dbusItem.subtitle)
                matched.subtitle = dbusItem.subtitle;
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
            matched.dbusEnhanced = true;
            matched.dbusAppId = dbusItem.appId;
        } else {
            standalone.push({
                id: `dbus:${dbusItem.appId}`,
                kind: 'dbus',
                appId: dbusItem.appId,
                busName: '',
                title: dbusItem.title || '',
                subtitle: dbusItem.subtitle || '',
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
                updatedAtMs: Math.max(0, Number(dbusItem.updatedAtMs) || 0),
                priority: Number.isFinite(dbusItem.priority) ? dbusItem.priority : 70,
                canControl: false,
                canSeek: false,
            });
        }
    }

    const combined = [...mprisList, ...standalone].filter(item => item.title || item.lyric);
    combined.sort((a, b) => {
        const scoreA = (a.playing ? 1000 : 0) + (Number(a.priority) || 0) * 10;
        const scoreB = (b.playing ? 1000 : 0) + (Number(b.priority) || 0) * 10;
        if (scoreA !== scoreB)
            return scoreB - scoreA;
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
