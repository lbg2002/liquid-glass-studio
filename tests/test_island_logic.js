import {
    classifyNotificationApp,
    computePillGlowCss,
    enrichBrowserMedia,
    formatMs,
    mergeActivities,
    normalizeAppRuleKey,
    pushToastId,
    selectPrimaryActivity,
    selectToastActivities,
    shouldRelocateClock,
} from '../extension/island/islandLogic.js';

function assert(cond, msg) {
    if (!cond)
        throw new Error(`Assertion failed: ${msg}`);
}

assert(formatMs(0) === '00:00', 'formatMs 0');
assert(formatMs(125000) === '02:05', 'formatMs 125s');

// Clock relocation policy
assert(shouldRelocateClock({islandEnabled: true, islandPosition: 'center', islandClockMode: 'auto'}, true) === true);
assert(shouldRelocateClock({islandEnabled: true, islandPosition: 'center', islandClockMode: 'auto'}, false) === false);
assert(shouldRelocateClock({islandEnabled: true, islandPosition: 'center', islandClockMode: 'always'}, false) === true);
assert(shouldRelocateClock({islandEnabled: true, islandPosition: 'center', islandClockMode: 'keep-center'}, true) === false);
assert(shouldRelocateClock({islandEnabled: true, islandPosition: 'center-left', islandClockMode: 'always'}, true) === false);
assert(shouldRelocateClock({islandEnabled: false, islandPosition: 'center', islandClockMode: 'always'}, true) === false);

// Merging MPRIS + D-Bus Live Activity enrichment
const mpris = [{
    id: 'mpris:org.mpris.MediaPlayer2.sodam',
    kind: 'mpris',
    busName: 'org.mpris.MediaPlayer2.sodam',
    desktopEntry: 'sodam',
    trackId: '/org/mpris/MediaPlayer2/sodam/track/1',
    canSeek: true,
    title: '童话',
    subtitle: '光良',
    lyric: '',
    nextLyric: '',
    accentHex: '',
    sourceLabel: '流光音乐',
    playing: true,
    positionMs: 10000,
    durationMs: 245000,
    updatedAtMs: 1000,
    priority: 50,
    canControl: true,
}];
const dbus = [
    {
        appId: 'sodam',
        mprisBusName: 'org.mpris.MediaPlayer2.sodam',
        lyric: '是不是我又做错了什么',
        nextLyric: '你哭着对我说',
        accentHex: '#57D7E8',
        updatedAtMs: 2000,
    },
    {
        appId: 'quick-chat',
        title: 'AI 正在回答…',
        subtitle: 'Quick Chat',
        sourceLabel: 'Quick Chat',
        playing: false,
        priority: 80,
        updatedAtMs: 1500,
    },
];

const merged = mergeActivities(mpris, dbus);
assert(merged.length === 2, `Expected 2 merged activities, got ${merged.length}`);
assert(merged[0].id === 'mpris:org.mpris.MediaPlayer2.sodam', 'Playing media should rank first');
assert(merged[0].lyric === '是不是我又做错了什么', 'D-Bus lyric should enrich MPRIS entry');
assert(merged[0].accentHex === '#57D7E8', 'D-Bus accentHex should enrich MPRIS entry');
assert(merged[0].canControl === true, 'Merged entry should preserve MPRIS control');
assert(merged[0].canSeek === true, 'Merged entry should preserve canSeek');
assert(merged[0].trackId === '/org/mpris/MediaPlayer2/sodam/track/1', 'Merged entry should preserve trackId');
assert(merged[0].desktopEntry === 'sodam', 'Merged entry should preserve desktopEntry');
assert(merged[1].id === 'dbus:quick-chat', 'Standalone D-Bus activity should appear');
assert(merged[1].canSeek === false && merged[1].canControl === false, 'Standalone D-Bus activity must disable seek/controls');

const selDefault = selectPrimaryActivity(merged, null);
assert(selDefault.current.id === 'mpris:org.mpris.MediaPlayer2.sodam', 'Default selects top entry');
assert(selDefault.index === 0, 'Default index 0');

const selPinned = selectPrimaryActivity(merged, 'dbus:quick-chat');
assert(selPinned.current.id === 'dbus:quick-chat' && selPinned.index === 1, 'Preferred id selects matching entry');

// Notification priority: fresh incoming notification takes lead briefly, expired steps behind playing media
const freshNotif = {
    id: 'notif:1',
    kind: 'notification',
    title: '新消息',
    body: '你好',
    playing: false,
    priority: 90,
    updatedAtMs: 3000,
    canControl: false,
    canSeek: false,
    canDismiss: true,
};
const withFresh = mergeActivities(mpris, dbus, [freshNotif]);
assert(withFresh[0].id === 'notif:1', 'Fresh notification (priority 90) should surface above playing media');

const settledNotif = {...freshNotif, priority: 30};
const withSettled = mergeActivities(mpris, dbus, [settledNotif]);
assert(withSettled[0].id === 'mpris:org.mpris.MediaPlayer2.sodam', 'Settled notification should yield back to playing media');

// Progress + custom actions preserved for external D-Bus activity (standalone and MPRIS-merged)
const dlMerged = mergeActivities([], [{
    appId: 'dl',
    kind: 'progress',
    title: 'Downloading',
    progress: 0.42,
    actions: [{id: 'cancel', label: 'Cancel'}],
    updatedAtMs: 5000,
}], []);
assert(dlMerged.length === 1 && dlMerged[0].progress === 0.42, 'D-Bus determinate progress preserved');
assert(dlMerged[0].actions.length === 1 && dlMerged[0].actions[0].id === 'cancel', 'D-Bus actions preserved');

const mprisActionMerged = mergeActivities(mpris, [{
    appId: 'sodam',
    title: 'Track One',
    actions: [{id: 'like', label: 'Like'}],
    updatedAtMs: 6000,
}], []);
assert(mprisActionMerged[0].actions?.length === 1 && mprisActionMerged[0].dbusAppId === 'sodam', 'MPRIS-merged D-Bus actions preserved');

// Pill glow CSS generation
const glowCss = computePillGlowCss('#FF66AA', true);
assert(glowCss.includes('background-gradient-start:') && glowCss.includes('rgba(255, 102, 170'), 'Pill glow CSS uses accent color');

// App notification rule normalization & matching
assert(normalizeAppRuleKey(' Bytedance-Feishu.desktop ') === 'bytedance-feishu', 'normalizeAppRuleKey strips .desktop');
assert(classifyNotificationApp(['QQ.desktop', 'QQ'], ['qq'], []) === 'pinned', 'Matches pinned app');
assert(classifyNotificationApp(['org.gnome.Nautilus.desktop'], ['nautilus'], ['nautilus']) === 'muted', 'Muted takes precedence over pinned');
assert(classifyNotificationApp(['wechat'], ['qq'], ['slack']) === 'default', 'Unmatched app stays default');

// Browser / web media enrichment
const bili = enrichBrowserMedia({
    busName: 'org.mpris.MediaPlayer2.chromium.instance1234',
    identity: 'Google Chrome',
    title: 'GNOME 50 深度体验_哔哩哔哩_bilibili',
    subtitle: '',
    url: 'https://www.bilibili.com/video/BV1xx411c7mD',
});
assert(bili.matched && bili.siteName === '哔哩哔哩', 'Bilibili site detected');
assert(bili.title === 'GNOME 50 深度体验', 'Bilibili suffix stripped');
assert(bili.sourceLabel === '哔哩哔哩 · Chrome' && bili.accentHex === '#FB7299', 'Bilibili sourceLabel & accent');

const ytMusic = enrichBrowserMedia({
    busName: 'org.mpris.MediaPlayer2.firefox.instance9',
    identity: 'Mozilla Firefox',
    title: 'Midnight City - YouTube Music',
    subtitle: 'M83',
    url: 'https://music.youtube.com/watch?v=123',
});
assert(ytMusic.matched && ytMusic.siteName === 'YouTube Music', 'YouTube Music site detected');
assert(ytMusic.title === 'Midnight City' && ytMusic.sourceLabel === 'YouTube Music · Firefox', 'YT Music cleaned title');

const nativePlayer = enrichBrowserMedia({
    busName: 'org.mpris.MediaPlayer2.sodam',
    identity: 'SodaM',
    title: '天亮以前说再见',
    subtitle: '徐化文',
});
assert(nativePlayer.matched === false && nativePlayer.title === '天亮以前说再见', 'Native player untouched');

// Notification toast stack queue: newest-first, deduped, capped at max, stale pruned
let toastIds = pushToastId([], 'notif:1', 3);
toastIds = pushToastId(toastIds, 'notif:2', 3);
toastIds = pushToastId(toastIds, 'notif:3', 3);
toastIds = pushToastId(toastIds, 'notif:1', 3);
assert(JSON.stringify(toastIds) === JSON.stringify(['notif:1', 'notif:3', 'notif:2']), 'pushToastId dedupes and moves latest first');
toastIds = pushToastId(toastIds, 'notif:4', 3);
assert(JSON.stringify(toastIds) === JSON.stringify(['notif:4', 'notif:1', 'notif:3']), 'pushToastId caps at maxItems');

const toastSelection = selectToastActivities(
    [
        {id: 'mpris:sodam', title: 'Song'},
        {id: 'notif:3', kind: 'notification', title: 'Three'},
        {id: 'notif:4', kind: 'notification', title: 'Four'},
    ],
    toastIds,
);
assert(
    toastSelection.cards.map(c => c.id).join(',') === 'notif:4,notif:3' &&
    toastSelection.activeToastIds.join(',') === 'notif:4,notif:3',
    'selectToastActivities preserves toast order and prunes dismissed/expired items',
);

print('ISLAND_LOGIC_OK');
