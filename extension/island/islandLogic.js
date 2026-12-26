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

export function extractOtpCode(title, body) {
    const text = `${title ?? ''}\n${body ?? ''}`;
    const cue = '验证码|取件码|动态码|校验码|\\b(?:otp|code|passkey|pin|verification|login|auth)\\b';
    const beforeCue = new RegExp(`(?:${cue})(?:\\s+is\\b|\\s*[为是])?[\\s:：=【\\[]*$`, 'iu');
    const afterCue = new RegExp(`^[\\s】\\]]*(?:是\\s*|is\\s+)?(?:(?:your|the)\\s+)?(?:(?:verification|pickup|login|auth)\\s+)?(?:${cue})`, 'iu');
    for (const match of text.matchAll(/[0-9]{4,8}/g)) {
        const code = match[0];
        if (Number(code) >= 2020 && Number(code) <= 2035 && code.length === 4)
            continue;
        if (/^(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$/.test(code))
            continue;
        const before = text.slice(Math.max(0, match.index - 64), match.index);
        const after = text.slice(match.index + code.length, match.index + code.length + 64);
        if (/[a-z\d]$|[\p{Sc}]\s*$|\d[./,:-]$/iu.test(before) ||
            /^[a-z\d]|^[./,:-]\d|^\s*(?:[\p{Sc}元年月日]|USD\b|CNY\b|RMB\b|EUR\b)/iu.test(after))
            continue;
        if (/\b(?:postal|zip|area|error|status|product|country|promo|discount|coupon|referral|tracking)\s+code(?:\s+is)?[\s:：=]*$/iu.test(before))
            continue;
        if (beforeCue.test(before) || afterCue.test(after))
            return code;
    }
    return '';
}

export function matchesBreakthroughKeyword(title, body, keywords = []) {
    const text = `${title ?? ''}\n${body ?? ''}`.toLowerCase();
    return keywords.some(keyword => {
        const normalized = typeof keyword === 'string' ? keyword.trim().toLowerCase() : '';
        return normalized !== '' && text.includes(normalized);
    });
}

export function groupNotificationsByApp(notifs = [], enabled = true) {
    if (!enabled)
        return notifs;
    const groupKey = notif => notif.isPinned || notif.pinned || notif.isOtp || notif.otpCode || notif.isKeywordBreakthrough
        ? ''
        : normalizeAppRuleKey(notif.desktopEntry) || normalizeAppRuleKey(notif.appId) || normalizeAppRuleKey(notif.sourceLabel);
    const result = [];
    for (let start = 0; start < notifs.length;) {
        const key = groupKey(notifs[start]);
        let end = start + 1;
        while (key && end < notifs.length && groupKey(notifs[end]) === key)
            end++;
        const group = notifs.slice(start, end);
        const lead = group.reduce((newest, notif) =>
            (notif.updatedAtMs ?? 0) >= (newest.updatedAtMs ?? 0) ? notif : newest);
        result.push(group.length === 1 ? lead : {
            ...lead,
            groupCount: group.length,
            groupedIds: group.map(notif => notif.notifId ?? notif.id),
            title: `${lead.title ?? ''} (共${group.length}条)`,
        });
        start = end;
    }
    return result;
}

const CALC_UNITS = {B: 1, KB: 1e3, MB: 1e6, GB: 1e9, TB: 1e12,
    KIB: 1024, MIB: 1024 ** 2, GIB: 1024 ** 3, TIB: 1024 ** 4};
const CALC_NUMBER = /^(?:\d+(?:\.\d*)?|\.\d+)/;

function parseArithmetic(text) {
    let offset = 0;
    const take = token => {
        while (/\s/.test(text[offset] ?? ''))
            offset++;
        if (!text.startsWith(token, offset))
            return false;
        offset += token.length;
        return true;
    };
    const unary = () => {
        if (take('+'))
            return unary();
        if (take('-'))
            return -unary();
        let value;
        if (take('(')) {
            value = sum();
            if (!take(')'))
                throw new Error('Missing closing parenthesis');
        } else {
            const number = CALC_NUMBER.exec(text.slice(offset));
            if (!number)
                throw new Error('Expected a number');
            offset += number[0].length;
            value = Number(number[0]);
        }
        return take('**') ? value ** unary() : value;
    };
    const product = () => {
        let value = unary();
        while (true) {
            if (take('*'))
                value *= unary();
            else if (take('/'))
                value /= unary();
            else if (take('%'))
                value %= unary();
            else
                return value;
            if (!Number.isFinite(value))
                throw new Error('Non-finite result');
        }
    };
    const sum = () => {
        let value = product();
        while (true) {
            if (take('+'))
                value += product();
            else if (take('-'))
                value -= product();
            else
                return value;
        }
    };
    const value = sum();
    return offset === text.length ? value : NaN;
}

export function evaluateQuickCalc(expr) {
    const text = typeof expr === 'string' ? expr.trim() : '';
    const failure = {ok: false, result: ''};
    if (!text || text.length > 512)
        return failure;
    const success = result => ({ok: true, result: String(result)});
    try {
        const units = /^(\d+(?:\.\d+)?|\.\d+)\s*(b|[kmgt]i?b)\s+(?:to|in)\s+(b|[kmgt]i?b)$/i;
        const conversion = units.exec(text);
        if (conversion) {
            const [, amount, from, to] = conversion;
            const value = Number(amount) * CALC_UNITS[from.toUpperCase()] / CALC_UNITS[to.toUpperCase()];
            return Number.isFinite(value) ? success(`${Number(value.toPrecision(15))} ${to}`) : failure;
        }
        if (/^-?\d{10,}$/.test(text)) {
            const millis = text.replace(/^-/, '').length === 13;
            return success(new Date(Number(text) * (millis ? 1 : 1000)).toISOString());
        }
        const iso = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,3})?)?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?)?$/.exec(text);
        if (iso) {
            const [, year, month, day] = iso;
            const dateOnly = `${year}-${month}-${day}`;
            if (!new Date(`${dateOnly}T00:00:00Z`).toISOString().startsWith(dateOnly))
                return failure;
            const milliseconds = Date.parse(text.replace(' ', 'T'));
            return Number.isFinite(milliseconds) ? success(milliseconds / 1000) : failure;
        }
        const value = parseArithmetic(text);
        return Number.isFinite(value) ? success(value) : failure;
    } catch (_error) {
        return failure;
    }
}

export function resolveAutomationOverrides(config = {}, ctx = {}) {
    const enabled = config.islandEnableAutomation !== false;
    const fullscreen = enabled && Boolean(ctx.hasFullscreenWindow);
    const width = config.islandCompactMaxWidth || 280;
    return {
        suppressNonCriticalToast: fullscreen || (enabled && (ctx.focusIds || []).some(id =>
            String(config.islandFocusApps || '').split(',').some(name =>
                name.trim() && name.trim().toLowerCase() === id.toLowerCase()))),
        compactMaxWidth: enabled && ctx.monitorWidth >= 2560
            ? Math.min(480, Math.max(width, Math.round(width * 1.2)))
            : width,
        effectiveRefraction: config.islandGlassRefraction !== false && !fullscreen && !(enabled && ctx.onBattery),
    };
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

export function mergeActivities(mprisActivities = [], dbusActivities = [], notifActivities = [], extraActivities = []) {
    const mprisList = mprisActivities.map(item => ({...item}));
    const standalone = [];

    for (const dbusItem of dbusActivities) {
        if (!dbusItem || (!dbusItem.title && !dbusItem.lyric && !dbusItem.body))
            continue;
        const matched = dbusItem.appId?.startsWith('agent:') || dbusItem.activation ? null : matchMprisTarget(dbusItem, mprisList);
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
                // Legacy external position reports use wall time; do not mix
                // their timestamp with the native MPRIS monotonic anchor.
                delete matched.positionAnchorMs;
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
                agentGeneration: dbusItem.agentGeneration,
                agentProfile: dbusItem.agentProfile,
                agentComponents: dbusItem.agentComponents,
                agentInteraction: dbusItem.agentInteraction,
                updatedAtMs: Math.max(0, Number(dbusItem.updatedAtMs) || 0),
                priority: Number.isFinite(dbusItem.priority) ? dbusItem.priority : 70,
                countdownEndMs: Number(dbusItem.countdownEndMs) || 0,
                replyPlaceholder: typeof dbusItem.replyPlaceholder === 'string' ? dbusItem.replyPlaceholder : '',
                category: typeof dbusItem.category === 'string' ? dbusItem.category : '',
                windowHint: typeof dbusItem.windowHint === 'string' ? dbusItem.windowHint : '',
                directActivation: dbusItem.directActivation === true,
                activation: dbusItem.activation || null,
                supportsReply: Boolean(dbusItem.replyPlaceholder),
                canControl: false,
                canSeek: false,
                canDismiss: true,
            });
        }
    }

    const notifs = (notifActivities || []).map(item => ({...item}));
    const extras = (extraActivities || []).map(item => ({...item}));
    const combined = [...mprisList, ...standalone, ...extras, ...notifs]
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

export function normalizeIdleStyle(style) {
    return style === 'fish' || !style ? 'whale' : style;
}

export function idleSignatureColor(value) {
    const raw = String(value || '').trim();
    if (/^#[0-9a-f]{6}$/i.test(raw))
        return raw;
    const m = raw.match(/^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*(?:0(?:\.\d+)?|1(?:\.0+)?))?\s*\)$/i);
    if (m && m.slice(1,4).every(n => Number(n) <= 255))
        return '#' + m.slice(1,4).map(n => Number(n).toString(16).padStart(2,'0')).join('');
    return '#8EDBFF';
}

export function idleWeatherColor(icon = '') {
    if (icon.includes('night')) return '#A8B9FF';
    if (icon.includes('storm')) return '#C4A1FA';
    if (icon.includes('snow')) return '#B8E8FF';
    if (icon.includes('showers')) return '#71B9FF';
    if (icon.includes('clear') || icon.includes('few-clouds')) return '#FFC66D';
    return '#B8CDDF';
}

// A continuous closed path: facing changes only when fully outside the clip.
export function whaleFrame(elapsedMs, width, height, actorW = 36, actorH = 22, periodSec = 46) {
    const t = Math.max(0, elapsedMs) / (Math.max(30, periodSec) * 1000) * Math.PI * 2;
    const x = width / 2 - (width / 2 + actorW / 2 + 8) * Math.cos(t) - actorW / 2;
    const y = (height - actorH) / 2 + (height * 0.48 + actorH * 0.18) * Math.sin(2 * t);
    return {x, y, facing: Math.sin(t) >= 0 ? 1 : -1};
}

export function idlePillActivity(config = {}, weather = null) {
    const style = normalizeIdleStyle(config.islandIdleStyle);
    if (style === 'hidden')
        return null;
    const activity = {kind: 'idle', id: 'idle:pill', idleStyle: style, iconName: 'weather-clear-symbolic', title: 'Liquid Shell'};
    if (style === 'weather') {
        const valid = weather && Number.isFinite(weather.temperatureC);
        activity.title = valid ? [`${Math.round(weather.temperatureC)}°C`, config.islandWeatherCompact ? '' : (weather.description && !/^[-—–]+$/.test(weather.description) ? weather.description : '未报'), config.islandWeatherShowCity ? weather.stationCity || weather.city || '' : ''].filter(Boolean).join('  ') : '天气待更新';
        activity.iconName = weather?.iconName === 'weather-severe-alert-symbolic' ? 'weather-few-clouds-symbolic' : weather?.iconName || 'weather-few-clouds-symbolic';
        activity.iconColor = idleWeatherColor(activity.iconName);
        activity.weather = weather;
    } else if (style === 'whale') {
        activity.title = '鲸游';
        activity.iconName = 'emblem-ok-symbolic';
    } else if (style === 'signature') {
        activity.title = String(config.islandSignatureText || '').replace(/\s+/g, ' ').trim().slice(0, 120) || 'Stay curious';
        activity.textColor = idleSignatureColor(config.islandSignatureColor);
        activity.bold = Boolean(config.islandSignatureBold);
    } else if (style === 'wave') {
        activity.title = '·  ◦  ●  ◦  ·';
        activity.iconColor = '#78D9EC';
    } else {
        activity.title = 'Liquid Shell';
        activity.iconName = 'emblem-ok-symbolic';
    }
    return activity;
}

// Presentation only: preserve real activity IDs, actions and selection.
export const ISLAND_STACK_SIDE_PADDING = 22;

// Budget in logical pixels, independent of the filename and last meter allocation.
export function fileCardLayout(activity, cardWidth) {
    const download = Boolean(activity?.folderPath);
    const fileCard = download || activity?.actions?.some(a => a.id === 'open-shot-dir');
    return {
        download,
        compact: Boolean(fileCard && cardWidth < 460),
        hideTag: Boolean(fileCard && cardWidth < 400),
    };
}

// The existing card-width setting denotes the standard surface including its
// one-pixel rims. Use the same logical width for every popup card, whatever
// its content or glass style, and only shrink it for the actual target area.
export function islandPopupGeometry(configuredWidth, workAreaWidth, scale = 1) {
    const requested = Math.max(360, Math.min(820, Number(configuredWidth) || 640));
    const margins = 8 * 2;
    const chrome = ISLAND_STACK_SIDE_PADDING * 2;
    const available = Math.max(1, Math.floor((workAreaWidth - margins) / Math.max(1, scale)));
    const cardW = Math.max(1, Math.min(requested, available - chrome));
    return {cardW, overlayW: Math.min(available, cardW + chrome)};
}

// All coordinates here are stage pixels. A secondary screen has no Shell panel.
export function islandBounds(monitor, work, panelHeight) {
    const left = Math.max(monitor.x, work.x);
    const right = Math.min(monitor.x + monitor.width, work.x + work.width);
    const top = Math.max(monitor.y + panelHeight, work.y);
    const bottom = Math.min(monitor.y + monitor.height, work.y + work.height);
    return {left, width: Math.max(1, right - left), top, bottom};
}

export function islandAnchor(left, width, overlayWidth, anchor) {
    const margin = Math.min(8, Math.max(0, (width - overlayWidth) / 2));
    const x = Math.round(Math.max(left + margin,
        Math.min(left + width - overlayWidth - margin, anchor - overlayWidth / 2)));
    return {x, pivot: Math.max(0, Math.min(1, (anchor - x) / overlayWidth))};
}

// Write only visible changes. Each record owns its actors for its lifetime.
export function syncProgressVisuals(rec, width, fraction, label) {
    const fill = Math.round(width * Math.max(0, Math.min(1, fraction)));
    const knob = Math.max(0, Math.min(width - 9, fill - 4));
    if (rec.trackWidth !== width) {
        if (rec.trackWidth === undefined)
            rec.progressTrack?.set_position(0, 4);
        rec.progressTrack?.set_size(width, 4);
        rec.trackWidth = width;
    }
    if (rec.filledWidth !== fill) {
        rec.progressFill?.set_width(fill);
        rec.filledWidth = fill;
    }
    if (rec.knobPosition !== knob) {
        rec.progressKnob?.set_position(knob, 2);
        rec.knobPosition = knob;
    }
    if (rec.timeLabel.visible !== Boolean(label))
        rec.timeLabel.visible = Boolean(label);
    if (label && rec.progressText !== label) {
        rec.timeLabel.clutter_text.set_text(label);
        rec.progressText = label;
    }
}

// Components carry their own progress; a plain finish is reported by the API
// as status/1 even if a previous component remains present. Never coerce null to 0.
export function isSingleProgressCard(a) {
    return Boolean(a?.agentGeneration && !a.agentAggregate && !a.agentInteraction &&
        !a.actions?.length && ['progress', 'status'].includes(a.kind) &&
        a.agentComponents?.length === 1 && a.agentComponents[0]?.type === 'progress' &&
        Number.isFinite(a.agentComponents[0].value) &&
        a.agentComponents[0].value >= 0 && a.agentComponents[0].value <= 1);
}

// The generic track has no separate phase name. If a rich component already
// renders the very same value, suppress only the generic duplicate; never
// discard named components (even two stages at the same percentage).
export function hasDuplicateAgentTrack(a) {
    return Boolean(a?.agentGeneration && Number.isFinite(a.progress) &&
        a.agentComponents?.some(item => item.type === 'progress' &&
            Number.isFinite(item.value) && Math.abs(item.value - a.progress) < 1e-9));
}

export function agentProgressValue(a) {
    if (!a?.agentGeneration || a.agentAggregate || a.agentInteraction || a.actions?.length ||
        !['progress', 'status'].includes(a.kind)) return null;
    if (a.kind === 'status' && a.progress === 1) return 1;
    if (isSingleProgressCard(a)) return a.agentComponents[0].value;
    if (a.agentComponents?.length) return null;
    return Number.isFinite(a.progress) && a.progress >= 0 && a.progress <= 1 ? a.progress : null;
}

export function agentPillPresentation(current, activities = [], preferredId = null) {
    if (!current?.agentGeneration || current.kind !== 'progress' || current.agentInteraction || preferredId)
        return current;
    const working = activities.filter(x => x.agentGeneration && x.kind === 'progress' &&
        !x.agentInteraction && !x.actions?.length);
    if (working.length < 2 || !working.some(x => x.id === current.id))
        return current;
    const profiles = new Set(working.map(x => x.agentProfile || x.appId || x.id));
    return {...current,
        title: profiles.size > 1 ? profiles.size + ' 个智能体工作中 · ' + working.length + ' 项任务' : working.length + ' 项任务进行中',
        lyric: '', iconName: 'system-run-symbolic', gicon: null, accentHex: '#8EDBFF',
        coverUri: '', coverPath: '', progress: undefined, agentAggregate: true,
    };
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
        if (act?.id) {
            byId.set(act.id, act);
            for (const alias of act.groupedIds || [])
                byId.set(alias, act);
        }
    }
    const cards = [];
    const activeToastIds = [];
    for (const id of toastIds) {
        const match = byId.get(id);
        if (match && !activeToastIds.includes(match.id)) {
            cards.push(match);
            activeToastIds.push(match.id);
        }
    }
    return {cards, activeToastIds};
}

export function resolveIslandCardStyle(config, effectiveMode = 'touch-only') {
    if (effectiveMode === 'paused' || effectiveMode === 'eco-css')
        return 'frosted-css';
    if (config?.islandCardStyle === 'frosted-css')
        return 'frosted-css';
    if (config?.islandCardStyle === 'liquid-glass')
        return 'liquid-glass';
    return config?.islandGlassRefraction === false ? 'frosted-css' : 'liquid-glass';
}

export function sanitizeWeatherCity(raw = '') {
    if (typeof raw !== 'string')
        return '';
    const cleaned = raw
        .replace(/[\x00-\x1f\x7f]/g, ' ')
        .trim()
        .replace(/^-+/, '')
        .replace(/\s+/g, ' ')
        .trim();
    return cleaned.slice(0, 80);
}

export function buildWeatherUrl(city = '') {
    const clean = sanitizeWeatherCity(city);
    if (!clean)
        return 'https://wttr.in/?format=j1&lang=zh';
    return `https://wttr.in/${encodeURIComponent(clean)}?format=j1&lang=zh`;
}

export function buildPrivacyActivity(state = {}) {
    const micActive = Boolean(state?.micActive);
    const cameraActive = Boolean(state?.cameraActive);
    const screenShareActive = Boolean(state?.screenShareActive);
    if (!micActive && !cameraActive && !screenShareActive)
        return null;

    const labels = [];
    if (screenShareActive)
        labels.push('屏幕共享');
    if (cameraActive)
        labels.push('摄像头');
    if (micActive)
        labels.push('麦克风');

    return {
        id: 'privacy:active',
        kind: 'status',
        sourceLabel: '隐私保护',
        title: `${labels.join(' · ')}使用中`,
        subtitle: micActive ? '敏感权限正在占用 · 展开可快捷静音' : '敏感权限正在被应用占用',
        iconName: screenShareActive
            ? 'media-record-symbolic'
            : (cameraActive ? 'camera-web-symbolic' : 'audio-input-microphone-symbolic'),
        accentHex: screenShareActive ? '#FF453A' : (micActive ? '#FF9F0A' : '#30D158'),
        actions: micActive ? [{id: 'mute-mic', label: '静音麦克风'}] : [],
        priority: 55,
        playing: false,
        canControl: false,
        canSeek: false,
        canDismiss: false,
        updatedAtMs: Date.now(),
    };
}

const STRICT_MEETING_RE = /(?:^|[^a-z0-9])(?:zoom\.us|us\.zoom\.zoom|zoom[-_. ]?(?:workplace|meeting)|wemeet(?:app)?|tencent[-_. ]?meeting|voov[-_. ]?meeting|feishu[-_. ]?meeting|google[-_. ]?meet|microsoft[-_. ]?teams|teams-for-linux|obs-studio|com\.obsproject\.studio)(?:$|[^a-z0-9])|腾讯会议|飞书会议|钉钉会议/i;

export function isMeetingContext(activeMeetingApp = '') {
    if (activeMeetingApp === true)
        return true;
    return typeof activeMeetingApp === 'string' && STRICT_MEETING_RE.test(activeMeetingApp);
}

export function isPinPlanDirectExpand(activity, actionId = 'expand') {
    return actionId === 'expand' && activity?.directActivation === true &&
        /^pinplan:note:[0-9a-f-]{36}$/i.test(activity.dbusAppId || activity.appId || '') &&
        activity.desktopEntry === 'com.github.paperhead.BetterNotes' &&
        Array.isArray(activity.actions) && activity.actions.some(a => a.id === 'expand');
}

export function shouldToastDbusActivity(prevRec, nextRec, payload = {}) {
    if (!nextRec || payload?.silent === true || nextRec.mprisBusName)
        return false;
    if (!(nextRec.title || nextRec.body))
        return false;
    if (!prevRec)
        return true;
    return prevRec.title !== nextRec.title || prevRec.body !== nextRec.body;
}

// Keep the initial size bounded on ultrawide panels and narrow displays.
export function overlayMotion(config, opening, width, lowPower = false, overlayWidth = 0) {
    const style = config?.islandAnimationStyle || 'spring';
    const disabled = config?.reduceMotion || style === 'none';
    const base = Math.max(150, Math.min(lowPower ? 150 : 600,
        Number(config?.islandAnimationDurationMs) || 300));
    const duration = disabled ? 0 : opening ? base : Math.round(base * 0.68);
    const fade = disabled || lowPower || style === 'fade';
    const fluid = style === 'fluid';
    const spring = style === 'spring';
    // Both inputs are in stage pixels, including on a scaled or constrained monitor.
    const target = overlayWidth > 0 ? overlayWidth :
        Math.max(360, Math.min(820, Number(config?.islandCardWidth) || 640)) + 44;
    const ratio = Math.max(0.38, Math.min(0.88, (Number(width) || 200) / target));
    return {
        duration,
        opacityMs: fade ? duration : Math.round(duration * (opening ? 0.62 : 0.85)),
        spring: opening && spring && !fade,
        scaleX: fade ? 1 : fluid ? ratio : spring ? 0.64 + ratio * 0.34 : 0.95,
        scaleY: fade ? 1 : fluid ? 0.42 : spring ? 0.69 : 0.91,
        offset: fade ? 0 : fluid ? -14 : spring ? -9 : -5,
        slide: !fade,
    };
}
