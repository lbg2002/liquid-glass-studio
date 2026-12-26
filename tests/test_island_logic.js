import {
    buildPrivacyActivity,
    buildWeatherUrl,
    classifyNotificationApp,
    computePillGlowCss,
    enrichBrowserMedia,
    evaluateQuickCalc,
    extractOtpCode,
    formatMs,
    groupNotificationsByApp,
    isMeetingContext,
    matchesBreakthroughKeyword,
    mergeActivities,
    normalizeAppRuleKey,
    pushToastId,
    resolveAutomationOverrides,
    resolveIslandCardStyle,
    sanitizeWeatherCity,
    idlePillActivity,
    whaleFrame,
    idleSignatureColor,
    selectPrimaryActivity,
    agentPillPresentation,
    isSingleProgressCard, agentProgressValue, hasDuplicateAgentTrack, islandPopupGeometry, fileCardLayout,
    islandBounds, islandAnchor, syncProgressVisuals,
    selectToastActivities,
    shouldRelocateClock,
    shouldToastDbusActivity,
    isPinPlanDirectExpand,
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

assert(extractOtpCode('验证码', '您的验证码为 048671，请勿分享') === '048671', 'preserves leading zero');
assert(extractOtpCode('快递', '取件码：8765') === '8765', 'pickup code');
assert(extractOtpCode('Login', '765432 is your verification code') === '765432', 'code before cue');
for (const body of ['123456789', '2020', '2035', '2026-11-29', '11/29', '20261129', '$9999', '¥12800',
    '4999.00', '1234元', '127.0.0.1:8080', 'v2.1234.7', 'error code is 5000'])
    assert(extractOtpCode('Code', body) === '', `rejects ${body}`);
assert(extractOtpCode('Reminder', '123456') === '', 'numeric text alone is not an OTP');
assert(matchesBreakthroughKeyword('Support', 'An URGENT request', ['', ' urgent ', null]), 'trimmed case-insensitive keyword');
assert(!matchesBreakthroughKeyword('Support', 'Normal request', ['  ', 'urgent']), 'blank keywords do not match');

const oldest = {id: 'old', desktopEntry: ' CHAT.desktop ', updatedAtMs: 1};
const newest = {id: 'new', appId: 'chat', title: 'Latest', updatedAtMs: 3};
const pinned = {id: 'pinned', appId: 'chat', isPinned: true};
const otp = {id: 'otp', appId: 'chat', otpCode: '1234'};
const breakthrough = {id: 'urgent', appId: 'chat', isKeywordBreakthrough: true};
const notifications = [newest, oldest, pinned, otp, breakthrough, {id: 'single', appId: 'chat'}];
assert(groupNotificationsByApp(notifications, false) === notifications, 'disabled grouping preserves input');
const grouped = groupNotificationsByApp(notifications);
assert(grouped.length === 5 && grouped[0].id === 'new' && grouped[0].groupCount === 2, 'newest group lead');
assert(grouped[0].groupedIds.join(',') === 'new,old' && grouped[0].title.includes('2'), 'group IDs and count hint');
assert(grouped[1] === pinned && grouped[2] === otp && grouped[3] === breakthrough, 'important cards remain separate');
assert(newest.title === 'Latest' && !newest.groupCount, 'grouping does not mutate the input');

for (const [expr, expected] of [
    ['(2 + 3) * 4 - 10 / 2 % 3', '18'], ['2 ** 3 ** 2', '512'], ['-2 ** 2', '-4'], ['2 ** -2', '0.25'],
    ['64GB to MB', '64000 MB'], ['2GiB in MiB', '2048 MiB'], ['1024KB to MB', '1.024 MB'],
    ['1700000000', '2023-11-14T22:13:20.000Z'], ['1700000000000', '2023-11-14T22:13:20.000Z'],
    ['2023-11-14T22:13:20Z', '1700000000'], ['2023-11-14T23:13:20+01:00', '1700000000'],
]) {
    const calc = evaluateQuickCalc(expr);
    assert(calc.ok && calc.result === expected, `calculation: ${expr}`);
}
for (const expr of ['1 / 0', '(1 + 2', '2(3)', 'Math.sqrt(4)', '2026-02-30', '9999999999999999999']) {
    const calc = evaluateQuickCalc(expr);
    assert(!calc.ok && calc.result === '', `rejects invalid input: ${expr}`);
}

const fullscreen = resolveAutomationOverrides({islandCompactMaxWidth: 280}, {hasFullscreenWindow: true, monitorWidth: 2560});
assert(fullscreen.suppressNonCriticalToast && !fullscreen.effectiveRefraction && fullscreen.compactMaxWidth === 336, 'fullscreen and wide-display overrides');
const disabled = resolveAutomationOverrides({islandEnableAutomation: false}, {hasFullscreenWindow: true, onBattery: true, monitorWidth: 2560});
assert(!disabled.suppressNonCriticalToast && disabled.effectiveRefraction && disabled.compactMaxWidth === 280, 'automation opt-out');
assert(!resolveAutomationOverrides({}, {onBattery: true}).effectiveRefraction, 'battery disables refraction');
assert(resolveAutomationOverrides({islandCompactMaxWidth: 460}, {monitorWidth: 2560}).compactMaxWidth === 480, 'wide display cap');

// Island card surface style resolution (independent of external plugins)
assert(resolveIslandCardStyle({syncBlurMyShell: false}, 'touch-only') === 'liquid-glass', 'defaults to built-in liquid-glass even without BMS');
assert(resolveIslandCardStyle({islandCardStyle: 'liquid-glass', syncBlurMyShell: false}, 'adaptive') === 'liquid-glass', 'explicit liquid-glass in adaptive mode');
assert(resolveIslandCardStyle({islandCardStyle: 'frosted-css'}, 'touch-only') === 'frosted-css', 'explicit frosted-css respected');
assert(resolveIslandCardStyle({islandCardStyle: 'liquid-glass'}, 'eco-css') === 'frosted-css', 'eco-css forces frosted-css');
assert(resolveIslandCardStyle({islandCardStyle: 'liquid-glass'}, 'paused') === 'frosted-css', 'paused forces frosted-css');
assert(resolveIslandCardStyle({islandGlassRefraction: false}, 'touch-only') === 'frosted-css', 'legacy fallback when islandCardStyle absent');

// Global weather city sanitization and URL building
assert(sanitizeWeatherCity('   ') === '', 'blank weather city collapses to empty');
assert(sanitizeWeatherCity('--Tokyo\n') === 'Tokyo', 'strips leading dashes and control chars');
assert(buildWeatherUrl('') === 'https://wttr.in/?format=j1&lang=zh', 'auto IP weather URL');
assert(buildWeatherUrl('Tokyo') === 'https://wttr.in/Tokyo?format=j1&lang=zh', 'Tokyo URL');
assert(buildWeatherUrl('上海') === `https://wttr.in/${encodeURIComponent('上海')}?format=j1&lang=zh`, 'Chinese city URL encoded');
assert(buildWeatherUrl('New York,US') === 'https://wttr.in/New%20York%2CUS?format=j1&lang=zh', 'City with space and country code');
assert(buildWeatherUrl('35.68,139.77') === 'https://wttr.in/35.68%2C139.77?format=j1&lang=zh', 'Lat/lon coordinates');

// Privacy indicator activity generation and ranking
assert(buildPrivacyActivity({micActive: false, cameraActive: false, screenShareActive: false}) === null, 'idle privacy returns null');
const micPriv = buildPrivacyActivity({micActive: true, cameraActive: false, screenShareActive: false});
assert(
    micPriv && micPriv.id === 'privacy:active' && micPriv.accentHex === '#FF9F0A' &&
    micPriv.iconName === 'audio-input-microphone-symbolic' && micPriv.actions?.[0]?.id === 'mute-mic',
    'mic privacy activity includes orange accent and mute action',
);
const camPriv = buildPrivacyActivity({micActive: false, cameraActive: true, screenShareActive: false});
assert(
    camPriv && camPriv.accentHex === '#30D158' && camPriv.iconName === 'camera-web-symbolic' &&
    camPriv.actions.length === 0,
    'camera privacy activity uses green accent and no mute action',
);
const screenPriv = buildPrivacyActivity({micActive: false, cameraActive: false, screenShareActive: true});
assert(
    screenPriv && screenPriv.accentHex === '#FF453A' && screenPriv.iconName === 'media-record-symbolic',
    'screen share privacy activity uses red accent',
);
const comboPriv = buildPrivacyActivity({micActive: true, cameraActive: true, screenShareActive: false});
assert(
    comboPriv && comboPriv.title.includes('摄像头') && comboPriv.title.includes('麦克风') &&
    comboPriv.actions?.[0]?.id === 'mute-mic',
    'combined mic + camera lists both permissions and retains mute action',
);
const mergedIdlePriv = mergeActivities([], [], [], [micPriv]);
assert(selectPrimaryActivity(mergedIdlePriv, null).current.id === 'privacy:active', 'privacy surfaces when idle');
const mergedMediaPriv = mergeActivities(mpris, [], [], [micPriv]);
assert(
    selectPrimaryActivity(mergedMediaPriv, null).current.id === 'mpris:org.mpris.MediaPlayer2.sodam',
    'playing media stays primary above privacy activity',
);

// Strict meeting context checks & D-Bus toast eligibility
assert(isMeetingContext('zoom.us Zoom Workplace') === true, 'detects real zoom.us meeting');
assert(isMeetingContext('wemeetapp') === true, 'detects wemeet');
assert(isMeetingContext('Google Meet - 团队同步') === true, 'detects Google Meet');
assert(isMeetingContext('腾讯会议') === true, 'detects Chinese meeting title');
assert(isMeetingContext('obs-studio') === true, 'detects obs-studio');
assert(isMeetingContext('firefox How to meet deadlines') === false, 'does not false-trigger on word meet');
assert(isMeetingContext('code teams.json') === false, 'does not false-trigger on word teams');
assert(isMeetingContext('antigravity zoom level settings') === false, 'does not false-trigger on word zoom');

const dbusRec1 = {title: '构建完成', body: '耗时 18s', mprisBusName: ''};
const dbusRec2 = {title: '构建完成', body: '耗时 19s', mprisBusName: ''};
assert(shouldToastDbusActivity(null, dbusRec1, {}) === true, 'toasts newly pushed standalone D-Bus activity');
assert(shouldToastDbusActivity(dbusRec1, dbusRec1, {progress: 0.5}) === false, 'skips toast on progress-only update');
assert(shouldToastDbusActivity(dbusRec1, dbusRec2, {}) === true, 'toasts when D-Bus activity title/body changes');
assert(shouldToastDbusActivity(null, dbusRec1, {silent: true}) === false, 'respects explicit silent flag');
assert(shouldToastDbusActivity(null, {...dbusRec1, mprisBusName: 'org.mpris.MediaPlayer2.vlc'}, {}) === false, 'skips toast for MPRIS enrichment');

print('ISLAND_LOGIC_OK');

// Idle display is not a real activity and must not displace notifications or media.
assert(idlePillActivity({islandIdleStyle:'hidden'}) === null, 'hidden idle preserves old behavior');
assert(idlePillActivity({}).kind === 'idle', 'idle fallback is visible');
assert(idlePillActivity({islandIdleStyle:'weather'}, {temperatureC:18, description:'多云'}).title.includes('18°C'), 'weather idle uses cached summary');
const groupedToast = {id:'notif:new', groupedIds:['notif:new','notif:old'], kind:'notification'};
const groupedToastResult = selectToastActivities([groupedToast], ['notif:old','notif:new']);
assert(groupedToastResult.cards.length === 1 && groupedToastResult.activeToastIds[0] === 'notif:new', 'group lead changes do not drop or duplicate toast');

const colorful = idlePillActivity({islandIdleStyle:'weather'}, {temperatureC:20, description:'Sunny', iconName:'weather-clear-symbolic'});
assert(colorful.title === '20°C  Sunny' && colorful.iconColor === '#FFC66D', 'weather removes face and colors icon');
assert(idlePillActivity({islandIdleStyle:'weather',islandWeatherCompact:true},{temperatureC:20,description:'Sunny'}).title === '20°C','compact weather');
assert(idlePillActivity({islandIdleStyle:'signature',islandSignatureText:'  Hello  World ',islandSignatureColor:'#AB1234',islandSignatureBold:true}).title === 'Hello World','signature');
assert(idleSignatureColor('rgba(10,20,30,1)') === '#0a141e','GTK color serialization');
assert(idleSignatureColor('red; padding:20px') === '#8EDBFF','reject unsafe color');
assert(idlePillActivity({islandIdleStyle:'fish'}).idleStyle === 'whale','legacy mode migrates');
const a = whaleFrame(0,280,25), b = whaleFrame(23000,280,25), c = whaleFrame(46000,280,25);
assert(a.x+36<0 && b.x>280 && Math.abs(a.x-c.x)<0.001,'whale turns fully outside both sides');
assert(whaleFrame(5750,280,25).y+22>25 && whaleFrame(17250,280,25).y<0,'vertical clipping');
assert(Math.abs(whaleFrame(22999,280,25).x-whaleFrame(23001,280,25).x)<0.01,'continuous turning point');

const wa={id:'dbus:agent:codex:a',appId:'agent:codex:a',agentProfile:'codex',agentGeneration:1,kind:'progress',title:'Build',progress:.4};
const wb={...wa,id:'dbus:agent:zcode:b',appId:'agent:zcode:b',agentProfile:'zcode',agentGeneration:2,title:'Test',progress:.8};
const agentGroupPill=agentPillPresentation(wa,[wa,wb]);
assert(agentGroupPill.title.includes('2 个智能体')&&agentGroupPill.progress===undefined,'aggregate without invented progress');
assert(agentGroupPill.id===wa.id&&wa.title==='Build','presentation preserves identity and source');
assert(agentPillPresentation(wa,[wa,wb],wa.id)===wa,'manual selection respected');
assert(agentPillPresentation(wa,[wa,{...wb,kind:'status'}])===wa,'completed item excluded');
assert(agentPillPresentation(wa,[wa,{...wb,agentInteraction:'confirm'}])===wa,'question excluded');
assert(agentPillPresentation(merged[0],[wa,wb,merged[0]])===merged[0],'media primary not replaced');
print('AGENT_PILL_GROUP_OK');
const componentProgress = (value, extra={}) => ({...wa, progress:undefined,
    agentComponents:[{type:'progress', label:'检查布局', value}], ...extra});
for (const value of [0, .28, .65, 1]) {
    const card = componentProgress(value);
    assert(isSingleProgressCard(card) && agentProgressValue(card) === value, 'component-only ' + value);
    assert(agentProgressValue({...wa,progress:value}) === value, 'plain ' + value);
}
const ca=componentProgress(.28);
assert(agentProgressValue({...ca,kind:'status'})===.28,'default card kind');
assert(agentProgressValue({...ca,kind:'status',progress:1})===1,'finish supersedes retained component');
assert(agentProgressValue(agentPillPresentation(ca,[ca,wb]))===null,'aggregate never borrows child progress');
assert(agentProgressValue(agentPillPresentation(ca,[ca,wb],ca.id))===.28,'explicit selection keeps progress');
for (const bad of [undefined, null, NaN, -1, 1.1, '0.28'])
    assert(agentProgressValue(componentProgress(bad)) === null,'no invented percentage');
for (const extra of [{agentInteraction:'input'}, {kind:'mpris'}, {agentGeneration:0},
    {actions:[{id:'cancel'}]}, {kind:'alert'}, {agentComponents:[...ca.agentComponents,{type:'metric'}]}]) {
    assert(!isSingleProgressCard({...ca,...extra}) && agentProgressValue({...ca,...extra})===null,
        'other presentations unchanged: ' + JSON.stringify(extra));
}
const dual=componentProgress(.68,{progress:.68});
assert(hasDuplicateAgentTrack(dual) && isSingleProgressCard(dual) && agentProgressValue(dual)===.68,
    'top-level and component 68% represent the same progress in the pill and card');
const rich={...dual,agentComponents:[...dual.agentComponents,{type:'metric',label:'Tests',value:'3/5'},
    {type:'progress',label:'第二阶段',value:.68}]};
assert(!isSingleProgressCard(rich) && hasDuplicateAgentTrack(rich) &&
    rich.agentComponents.filter(item=>item.type==='progress').length===2,'keep both named stage meters; hide only generic copy');
assert(!hasDuplicateAgentTrack({...dual,progress:.24}), 'different total and phase values both survive in generic rich cards');
assert(!hasDuplicateAgentTrack({...dual,agentGeneration:undefined}), 'untouched non-agent meter');
print('AGENT_PROGRESS_PRESENTATION_OK');
for (const [setting,monitor,scale,card,outer] of [
    [640,1440,1,640,684], [640,640,1,580,624], [640,420,1,360,404],
    [640,720,2,308,352], [undefined,1920,1,640,684], [280,1920,1,360,404],
    [900,1920,1,820,864], [460,1920,1,460,504],
]) {
    const bounds = islandPopupGeometry(setting, monitor, scale);
    assert(bounds.cardW === card && bounds.overlayW === outer && outer * scale <= monitor - 16,
        'common popup width / actual monitor bound ' + monitor + '/' + scale + ':' + setting);
}
const downloadCard = {folderPath:'/downloads', title:'LensFlow-Full-0.5.4-ARM64.apk.' + '8'.repeat(100)};
for (const [width, compact, hideTag] of [[640,false,false],[460,false,false],[459,true,false],
    [400,true,false],[360,true,true],[308,true,true],[640,false,false]]) {
    const layout = fileCardLayout(downloadCard, width);
    assert(layout.download && layout.compact === compact && layout.hideTag === hideTag,
        'download layout after resize ' + width);
}
assert(fileCardLayout({actions:[{id:'open-shot-dir'}]},360).compact, 'three screenshot buttons');
assert(!fileCardLayout({kind:'notification'},360).hideTag, 'retain notification source');
print('SHARED_POPUP_GEOMETRY_OK');

assert(resolveAutomationOverrides({islandFocusApps:'Wps, Code'},{focusIds:['code']}).suppressNonCriticalToast,'focus case');
assert(!resolveAutomationOverrides({islandFocusApps:'Code'},{focusIds:['codex']}).suppressNonCriticalToast,'exact application only');
assert(!resolveAutomationOverrides({islandEnableAutomation:false,islandFocusApps:'Code'},{focusIds:['code']}).suppressNonCriticalToast,'automation disabled');

import {overlayMotion} from '../extension/island/islandLogic.js';
{
    const cfg={islandAnimationStyle:'fluid',islandCardWidth:640};
    const open=overlayMotion(cfg,true,240);
    const close=overlayMotion(cfg,false,240);
    if(open.scaleX!==0.38 || close.scaleX!==open.scaleX || close.duration>=open.duration ||
       overlayMotion(cfg,true,2000).scaleX!==0.88 ||
       overlayMotion({...cfg,reduceMotion:true},true,200).duration!==0 ||
       overlayMotion(cfg,true,240,true).slide ||
       !overlayMotion({},true,200).spring)
        throw Error('overlay motion bounds');
}

import {dockPoint, snapTarget, EDGE_SIZES} from '../extension/core/dropHubGeometry.js';
{
    const landscape={x:0,y:0,width:2560,height:1440};
    const portrait={x:-1080,y:-320,width:1080,height:1920};
    function verify(ok, message) {
        if (!ok) throw Error(message);
    }
    const t=snapTarget(landscape,32,1264,33,'right');
    verify(t.edge==='top' && t.offset===0.5 && t.y===32,'top panel center magnet');
    verify(t.width===72 && t.height===20,'compact top snap preview');
    const side=snapTarget(landscape,32,2559,700,'right');
    verify(side.width===20 && side.height===64,'compact side snap preview');
    verify(snapTarget(landscape,32,50,73,'left').edge==='left','corner hysteresis');
    verify(snapTarget(landscape,32,50,40,'left').edge==='top','corner release');
    verify(snapTarget(portrait,0,-1,1560,'top').edge==='right','secondary right edge');
    for (const [m,h] of [[landscape,32],[portrait,0]]) {
        for(let u=0;u<=20;u++) for(let v=0;v<=20;v++) {
            const target=snapTarget(m,h,m.x+u*m.width/20,m.y+v*m.height/20);
            const {edge,offset}=target;
            const {x,y}=dockPoint(m,h,edge,offset);
            const size=EDGE_SIZES[edge];
            verify(offset>=0 && offset<=1 && x>=m.x && y>=m.y+h &&
                x+size.width<=m.x+m.width && y+size.height<=m.y+m.height,'drawer outside display');
            verify(edge==='top' ? target.x+target.width/2===x+size.width/2 :
                target.y+target.height/2===y+size.height/2,'preview mismatch');
        }
    }
    print('DOCK_GEOMETRY_OK');
}

const directNote = {appId:'pinplan:note:12345678-1234-1234-1234-123456789abc', desktopEntry:'com.github.paperhead.BetterNotes', directActivation:true,actions:[{id:'expand'}]};
assert(isPinPlanDirectExpand(directNote), 'registered PinPlan expand uses exact activation');
assert(!isPinPlanDirectExpand(directNote,'complete_next'), 'other actions unaffected');
assert(!isPinPlanDirectExpand({...directNote,directActivation:false}), 'old client uses legacy action');
assert(!isPinPlanDirectExpand({...directNote,desktopEntry:'other.app'}), 'other apps cannot request PinPlan activation');

import {RenderQueue} from '../extension/island/renderQueue.js';
{
    const sources=new Map(),delivered=[];
    let seq=0;
    const q=new RenderQueue({
        schedule:cb=>{const id=++seq;sources.set(id,cb);return id;},
        cancel:id=>sources.delete(id),
        render:pending=>delivered.push(pending),
    });
    for(let i=0;i<100;i++)q.request();
    q.request('first');q.request('second');q.request('first');
    assert(sources.size===1,'provider burst uses one idle');
    const old=[...sources.values()][0];
    assert(q.flush()&&sources.size===0,'urgent flush removes queued source');
    assert(delivered.length===1&&delivered[0].join(',')==='second,first','urgent flush preserves unique banners');
    old();assert(delivered.length===1,'stale idle ignored');
    q.request('cancelled');const late=[...sources.values()][0];q.cancel();late();
    assert(sources.size===0&&delivered.length===1,'disable cancels banners and stale idle');
    q.request();const [id,callback]=[...sources.entries()][0];sources.delete(id);callback();
    assert(delivered.length===2&&delivered[1].length===0,'next ordinary event renders once');
    assert(!q.flush(),'no idle source while quiet');
    print('RENDER_QUEUE_OK');
}

{
    const cfg = {islandAnimationStyle:'fluid', islandAnimationDurationMs:320};
    const open = overlayMotion(cfg,true,360,false,720);
    const close = overlayMotion(cfg,false,360,false,720);
    if (open.scaleX !== .5 || open.opacityMs >= open.duration || close.duration >= open.duration ||
        overlayMotion(cfg,true,720,false,1440).scaleX !== open.scaleX)
        throw Error('scaled capsule geometry or motion timing');
    for (const style of ['none','smooth','spring','fade','fluid']) {
        const config = {...cfg, islandAnimationStyle: style};
        for (const opening of [true,false]) {
            const reduced = overlayMotion({...config,reduceMotion:true},opening,240);
            const eco = overlayMotion(config,opening,240,true);
            if (reduced.duration || reduced.opacityMs || reduced.offset || reduced.slide ||
                eco.duration > 150 || eco.scaleX !== 1 || eco.scaleY !== 1 || eco.spring)
                throw Error('motion accessibility ' + style);
        }
    }
    print('MOTION_POLICY_OK');
}

{
    const portrait = {x: -1080, y: -480, width: 1080, height: 1920};
    const work = {x: -1120, y: -480, width: 1120, height: 1900};
    const bounds = islandBounds(portrait, work, 0);
    assert(bounds.top === -480 && bounds.width === 1080 && bounds.left === -1080, 'secondary monitor');
    assert(islandBounds(portrait, work, 36).top === -444, 'reserve primary panel');
    const center = islandAnchor(-1080, 1080, 684, -540);
    assert(center.x === -882 && center.pivot === .5, 'portrait origin');
    const clamped = islandAnchor(72, 1200, 680, 100);
    assert(clamped.x === 80 && clamped.pivot === 20 / 680, 'edge pivot');
    let writes = 0;
    const count = () => writes++;
    const rec = {progressTrack: {set_position: count, set_size: count},
        progressFill: {set_width: count}, progressKnob: {set_position: count},
        timeLabel: {visible: false, clutter_text: {set_text: count}}};
    syncProgressVisuals(rec, 200, .5, '剩余 00:45');
    assert(writes === 5 && rec.timeLabel.visible, 'first render');
    for (let i = 0; i < 1000; i++)
        syncProgressVisuals(rec, 200, .501, '剩余 00:45');
    assert(writes === 5, 'unchanged pixel and second');
    syncProgressVisuals(rec, 200, .51, '剩余 00:44');
    assert(writes === 8, 'only fill knob and text changed');
    syncProgressVisuals(rec, 320, .51, '');
    assert(writes === 11 && !rec.timeLabel.visible, 'resize and hide time');
    syncProgressVisuals(rec, 146, 1, '');
    assert(rec.trackWidth === 146 && rec.filledWidth === 146, 'shrink meter when file actions appear');
}
