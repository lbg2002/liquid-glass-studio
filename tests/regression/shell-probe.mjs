// Offline characterization, Node 24. No network, display, D-Bus or installed settings.
// Run in a separate process. Observations are not golden values or GNOME timings.
import {registerHooks} from 'node:module';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

const timers = new Map();
let serial = 0, now = 100000, starts = 0, kills = 0;
Date.now = () => now;
function add(_priority, ms, fn) {
    timers.set(++serial, {ms, fn});
    return serial;
}
function fire(id) {
    const timer = timers.get(id);
    assert.ok(timer, 'missing timer');
    timers.delete(id);
    timer.fn();
}
const remove = id => timers.delete(id);
const fixture = {
    timeout_add: add, timeout_add_seconds: (p,s,f) => add(p,s*1000,f),
    Source: {remove}, source_remove: remove, AnimationMode: {}, Point: class {},
    Variant: class {constructor(_type, values) {this.values = values;}},
    Cancellable: class {cancel() {}},
    NetworkMonitor: {get_default: () => ({get_network_available: () => true})},
    SubprocessFlags: {}, Subprocess: {new() {
        starts++;
        return {
            communicate_utf8_async(_input, _cancel, done) {this.done = done;},
            force_exit() {kills++; this.done(this);},
            communicate_utf8_finish() {throw Error('cancelled by fixture');}
        };
    }},
    UriFlags: {}, uri_resolve_relative: (base, rel) => new URL(rel,base).href,
    filename_from_uri: uri => [fileURLToPath(uri)],
    File: {new_for_path: path => ({load_contents: () => [true,readFileSync(path)]})}
};
globalThis.fixture = fixture;
registerHooks({resolve(spec, ctx, next) {
    if (/^(gi|resource):/.test(spec) || spec.includes('/effects/')) {
        const code = 'export default globalThis.fixture; export const Urgency={CRITICAL:3};' +
            'export const layoutManager={addTopChrome(){},removeChrome(){}}; export class Extension {} export class LiquidLensOverlayEffect {} export class LiquidBackdropGlassEffect {}';
        return {url:'data:text/javascript,'+encodeURIComponent(code),shortCircuit:true};
    }
    return next(spec,ctx);
}});
const expected = {
    S1:{writes:1,titleInSettings:false}, S2:{banners:1}, S3:{firstVisible:false,secondVisible:false},
    S4:{starts:1,kills:0}, S5:{rendered:1,shown:1},
    S6:{error:'RENDER_FAILED',activities:0,registry:0,timers:0},
    S7:{more:false,retries:4}, S8:{durations:[]}, S9:{saves:1,draft:'draft'},
    S10:{button80:true,button81:false}, S11:{slots:['2026-12-12T11:00']},
    S12:{incoming:1,shown:1}, S13:{track:'/B',positionMs:2000},
    S14:{high:null,low:null}, S15:{lists:50,rows:1275},
    S16:{failure:null,retained:false,trace:['_mpris','_dbus','_notifications','_osd','_hardware','_workflow','_catalog','clock','render','hub','status']}
};
function report(id,data) {
    for (const [key,value] of Object.entries(expected[id]))
        assert.deepEqual(data[key],value,id+' '+key);
    console.log(id,JSON.stringify(data));
}
const {default: Extension} = await import('../../extension/extension.js');
const {NotificationProvider} = await import('../../extension/island/providers/notificationProvider.js');
const {WorkflowProvider} = await import('../../extension/island/providers/workflowProvider.js');
const {DbusActivityProvider} = await import('../../extension/island/providers/dbusActivityProvider.js');
const {IslandController} = await import('../../extension/island/islandController.js');
const {IslandToolsPanel} = await import('../../extension/island/islandToolsPanel.js');
const {SurfaceBinder} = await import('../../extension/core/surfaceBinder.js');

const title = '验证码 123456';
const ctl = Object.assign(Object.create(IslandController.prototype), {
    _current:{title}, _activities:[], _clock:{}, _notifications:{getUnreadCount:()=>1},
    _view:{}, _catalog:{}, _config:{islandEnabled:true}, _caffeineCookie:0
});
let last = '', writes = 0;
const ext = Object.assign(Object.create(Extension.prototype), {
    _settings:{get_string:()=>last,set_string:(_k,str)=>{last=str; writes++;}},
    _island:ctl, _effective:{}, _powerState:{}, _binderStats:{}, _bms:{}
});
for (let i=0; i<100; i++) {now+=10; ext._publishStatusSnapshot();}
report('S1',{writes, titleInSettings:last.includes(title)});

let banners=0, changes=0, reads=0;
const provider = new NotificationProvider({
    onChanged:()=>{changes++; provider.getActivities();},
    onIncomingNotification:()=>banners++
});
provider._running=true;
const get = provider.getActivities.bind(provider);
provider.getActivities = () => {reads++; return get();};
const n = {title:'任务',body:'已完成',connect:()=>1,disconnect(){}};
provider._onNotificationAdded({title:'样例'},n,false);
now+=300;
provider._onRequestBanner(null,n);
report('S2',{banners,changes,reads});
provider._rememberDismissed({title,body:'取件码 654321'});
const [hist] = provider.getRecentDismissed();
report('S3',{firstVisible:hist.title.includes('123456'),secondVisible:hist.body.includes('654321')});
provider.destroy();

const weather = new WorkflowProvider();
weather.configure({weather:true,weatherCity:'Tokyo',weatherSource:'wttr'});
await new Promise(resolve=>setImmediate(resolve));
const scope = weather._features.get('weather');
const retry = scope._timers.get('weather-refresh');
if (retry && timers.get(retry).ms<=1000) fire(retry);
report('S4',{starts,kills});
weather.destroy();

let rendered=0, shown=0;
ctl._recompute=()=>{rendered++;};
ctl._view.showNotificationToast=()=>{shown++;};
const dbus = new DbusActivityProvider({
    onChanged:()=>ctl._recompute(true), onToastActivity:a=>ctl._onProviderToast(a)
});
dbus._running=true;
const req={op:'create',id:'demo',token:'a'.repeat(64),payload:{title:'demo',ttlMs:15000}};
assert.ok(dbus._agents.run(req).ok);
report('S5',{rendered,shown});
const broken = new DbusActivityProvider({onChanged:()=>{throw Error('fixture');}});
broken._running=true;
let result;
const oldError=console.error;
try {
    console.error=()=>{};
    broken.AgentActivityAsync([JSON.stringify(req)],{
        return_value:v=>{result=JSON.parse(v.values[0]);}
    });
} finally {console.error=oldError;}
report('S6',{error:result.error?.code,activities:broken.getActivities().length,
    registry:broken._agents.entries.size,timers:broken._ttlTimers.size});

const binder = new SurfaceBinder({});
binder._dockContainer={};
binder._tryBindDock(binder._dockContainer);
let retries=0;
while (binder._rescanTimerId && retries<240) {
    fire(binder._rescanTimerId);
    retries++;
}
report('S7',{retries,more:Boolean(binder._rescanTimerId)});
const durations=[];
binder._config={springDurationMs:0,reduceMotion:true};
binder._ensureEffect=()=>null;
const rec={kind:'dock-icon',scalable:true,actor:{ease:v=>durations.push(v.duration)}};
binder._beginHover(rec);
binder._endHover(rec);
report('S8',{durations});

let saves=0;
const tools=Object.assign(Object.create(IslandToolsPanel.prototype),{
    _handlers:{saveScratchpad:()=>{saves++;return false;}},
    _panel:{visible:true,destroy_all_children(){}},
    _activeTool:'scratch',_scratchDirty:true,_scratchDraft:'draft',refresh(){}
});
tools.openTool('calc');
tools.closeTool();
report('S9',{saves,draft:tools._scratchDraft});

const {validateAgentPayload} = await import('../../extension/island/agentProtocol.js');
const accepts = input => {
    try { validateAgentPayload(input); return true; } catch { return false; }
};
const buttons=[{type:'button',id:'ok',label:'OK'}];
report('S10',{button80:accepts({title:'X'.repeat(80),components:buttons}),
    button81:accepts({title:'X'.repeat(81),components:buttons}),
    emoji81:accepts({title:'🐳'.repeat(81)})});

const {normalizeMeteo} = await import('../../extension/island/weatherModel.js');
const forecast=normalizeMeteo({
    current:{time:'2026-12-12T08:00',temperature_2m:5},
    utc_offset_seconds:0,
    hourly:{time:['2026-12-12T08:00','2026-12-12T09:00','2026-12-12T11:00']}
}, {city:'demo'},'demo',Date.parse('2026-12-12T10:30Z'));
report('S11',{slots:forecast.hourly.map(x=>x.time)});

let incoming=0;
const critical = new NotificationProvider({onIncomingNotification:id=>{
    incoming++;
    ctl._activities=critical.getActivities();
    ctl._onIncomingNotification(id);
}});
critical._running=true;
ctl._notifications=critical;
ctl.setFocusContext({hasFullscreen:true,suppressNonCriticalToast:true});
shown=0;
critical._onNotificationAdded({title:'App'},{...n,urgency:3},false);
report('S12',{incoming,shown});
critical.destroy();

const {MprisProvider} = await import('../../extension/island/providers/mprisProvider.js');
const pending=[];
fixture.DBusCallFlags={};
fixture.DBus={session:{call(...args){pending.push(args.at(-1));}}};
const media = new MprisProvider();
media._running=true;
const player = {busName:'org.mpris.MediaPlayer2.demo',trackId:'/A',durationMs:120000};
media._players.set(player.busName,player);
media.refreshPosition(player.busName);
media._applyChangedProps(player,{Metadata:{'mpris:trackid':'/B','xesam:title':'B','mpris:length':120000000}});
media.refreshPosition(player.busName);
const connection = {call_finish:val=>({deepUnpack:()=>[val]})};
pending[1](connection,2000000);
pending[0](connection,80000000);
report('S13',{track:player.trackId,positionMs:player.positionMs});

const {normalizeNmc} = await import('../../extension/island/weatherModel.js');
const tomorrow = {date:'2026-12-13',day:{weather:{temperature:14}},night:{weather:{temperature:5}}};
const station = normalizeNmc({data:{real:{weather:{temperature:8},station:{city:'上海'}},
    predict:{detail:[tomorrow]}}},'上海',Date.parse('2026-12-12T03:00Z'));
report('S14',{firstDay:station.daily[0].date,high:station.maxTempC,low:station.minTempC});

let rows=0, lists=0;
const burst = new NotificationProvider({onChanged:()=>burst.getActivities()});
burst._running=true;
const original=burst.getActivities.bind(burst);
burst.getActivities=()=>{lists++;rows+=burst._items.size;return original();};
for(let i=0;i<50;i++) burst._onNotificationAdded({title:'App'},{...n},false);
report('S15',{lists,rows});
burst.destroy();

const trace=[];
const island=Object.create(IslandController.prototype);
for (const key of ['_mpris','_dbus','_notifications','_osd','_hardware','_workflow','_catalog'])
    island[key]={destroy(){trace.push(key);}};
island._notifications.setFocusQuietContext=()=>{};
island._view={refreshToolPanel(){},render(){trace.push('render');}};
island._clock={sync(){trace.push('clock');}};
island._current={title:'before'};
const app=Object.assign(Object.create(Extension.prototype),{
    _island:island, _powerState:{onBattery:false}, _readDesktopContext:()=>({}),
    _readConfig:()=>({islandEnabled:false, islandEnableDropShelf:true}),
    _style:{apply(){}}, _bms:{sync(){}}, _binder:{update(){},getStats(){return {};}},
    _dropHub:{update(){trace.push('hub');}},_publishStatusSnapshot(){trace.push('status');}
});
let failure=null;
try {app._applyAll();} catch (e) {failure=e.message;}
report('S16',{failure,trace,retained:Boolean(island._current)});

globalThis.print=msg=>console.log('test_power_policy.js',msg);
await import('../../tests/test_power_policy.js');

// A burst schedules one idle. Grouped IDs resolve only after the list exists.
fixture.idle_add = (priority, fn) => add(priority,0,fn);
let flushes = 0;
const bannersSeen = [];
const grouped = Object.assign(Object.create(IslandController.prototype), {
    _config:{islandEnabled:true}, _pendingBanners:new Set(),
    _recompute(){flushes++;this._activities=[{id:'lead',groupedIds:['msg49','msg48']}];},
    _onIncomingNotification:id=>bannersSeen.push(id)
});
const beforeBurst = timers.size;
for(let j=0;j<50;j++) grouped._scheduleRender('msg'+j);
assert.equal(timers.size,beforeBurst+1);
fire(grouped._frameId);
assert.equal(flushes,1);
assert.deepEqual(bannersSeen,['lead']);
grouped._scheduleRender('next');
grouped._cancelRender();
assert.equal(timers.size,beforeBurst);
grouped._config.islandPillWheelAction='activity';
grouped._activities=[{id:'first'},{id:'second'}];
grouped._current=grouped._activities[0];
grouped._handlePillWheel(1);
assert.equal(grouped._preferredId,'second');
console.log('BURST_CANCEL_WHEEL_OK');

// Snap feedback must reuse its actor, never capture input, and disappear on detach.
{
    const {DropHubCoordinator} = await import('../../extension/core/dropHubCoordinator.js');
    const hub = new DropHubCoordinator();
    let made=0, destroyed=0, committed=null;
    fixture.Widget=class {
        constructor(opts) { assert.equal(opts.reactive,false); made++; }
        set_size(width,height) { Object.assign(this,{width,height}); }
        set_position(x,y) { Object.assign(this,{x,y}); }
        destroy() { destroyed++; }
    };
    hub._target=()=>({edge:'left',offset:0.31,x:0,y:350,width:8,height:108});
    hub._onEdgeChanged=(edge,percent)=>{ committed=[edge,percent]; };
    hub._snapWindow=()=>{};
    hub._previewSnap();
    hub._previewSnap();
    assert.equal(made,1);
    hub._snapAfterDrag({});
    assert.deepEqual(committed,['left',31]);
    const pending=hub._snapTimerIds.slice();
    hub._detachWindow();
    hub._detachWindow();
    assert.equal(destroyed,1);
    assert.ok(pending.length && pending.every(id=>!timers.has(id)));
    console.log('HUB_PREVIEW_DISPOSED');
}

{
    const {DropHubCoordinator,acceptsEdgeDrag} = await import('../../extension/core/dropHubCoordinator.js');
    assert.equal(acceptsEdgeDrag(['text/plain']),false);
    assert.equal(acceptsEdgeDrag(['application/vnd.portal.filetransfer']),true);
    const hub=new DropHubCoordinator();
    let onChange, pending, disconnected=false, reads=0;
    const selection={
        connect(name,cb) {assert.equal(name,'owner-changed'); onChange=cb; return 77;},
        disconnect(id) {assert.equal(id,77);disconnected=true;},
        get_mimetypes(){reads++;return ['text/uri-list'];}
    };
    const sent=[];
    const stream={
        write_bytes_async(bytes,_priority,_cancel,cb){sent.push(bytes[0]);pending=cb;},
        write_bytes_finish(){return 1;}
    };
    globalThis.display={get_selection:()=>selection};
    fixture.SelectionType={SELECTION_DND:2};
    fixture.Bytes=class {constructor(data){return data;}};
    hub._wakeEnabled=true;
    hub._dragChannel={stream,sent:false,desired:false};
    hub._watchDragZone();
    onChange(selection,0,{});
    assert.equal(reads,0);
    onChange(selection,2,{});
    onChange(selection,2,null);
    assert.deepEqual(sent,[1]);
    pending(stream);
    pending(stream);
    assert.deepEqual(sent,[1,0]);
    hub._unwatchDragZone();
    assert.ok(disconnected);
    console.log('HUB_DRAG_CHANNEL_OK');
}
