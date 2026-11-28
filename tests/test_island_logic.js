import {
    formatMs,
    mergeActivities,
    selectPrimaryActivity,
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

print('ISLAND_LOGIC_OK');
