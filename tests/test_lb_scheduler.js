import {BridgeScheduler,resolveBridgeInterval} from '../extension/island/bridge/scheduler.js';
import {BridgeStore} from '../extension/island/bridge/store.js';
import {projectBridgeDownload} from '../extension/island/bridge/projection.js';
function ok(v,m){if(!v)throw Error(m);}
const power={onBatteryKnown:true,powerProfileKnown:true,onBattery:false,powerProfile:'performance'};
ok(resolveBridgeInterval({power})===500,'performance');
ok(resolveBridgeInterval({power,user:'eco'})===5000,'user cap');
ok(resolveBridgeInterval({power:{...power,onBatteryKnown:false}})===2000,'unknown');
ok(resolveBridgeInterval({power:{...power,onBattery:true}})===2000,'battery');
ok(resolveBridgeInterval({power,suspended:true})===null,'suspended');
let now=0,id=0,timers=new Map(),batches=[];
const s=new BridgeScheduler({clock:()=>now,schedule:(ms,cb)=>{timers.set(++id,{at:now+ms,cb});return id;},cancel:i=>timers.delete(i),flush:x=>batches.push(x),interval:1000});
function advance(n){now=n;for(const [i,t] of [...timers])if(t.at<=now){timers.delete(i);t.cb();}}
ok(timers.size===0,'idle');
for(let i=0;i<1000;i++)s.put('x',i);
ok(timers.size===1,'one timer');advance(1);
ok(batches.length===1&&batches[0][0][1]===999,'latest value');
s.put('x',1000);s.urgent('x','done');ok(timers.size===0,'terminal clears pending');
s.put('x',2000);s.setInterval(5000);advance(1001);ok(batches.length===2,'no stale interval');
advance(5001);ok(batches.length===3,'new deadline');
s.put('x',3);s.setInterval(null);ok(timers.size===0&&!s.put('x',4),'disabled');
s.destroy();
// All 32 tasks drain in one policy window, yielding after 16 per callback.
let now2=0,id2=0,t2=new Map(),b2=[];
const multi=new BridgeScheduler({clock:()=>now2,schedule:(ms,cb)=>{t2.set(++id2,{at:now2+ms,cb});return id2;},cancel:i=>t2.delete(i),flush:x=>b2.push(x),interval:2000});
for(let i=0;i<32;i++)multi.put('t'+i,i);
function step(n){now2=n;for(const [i,t] of [...t2])if(t.at<=now2){t2.delete(i);t.cb();}}
step(1);ok(b2.length===1&&b2[0].length===16,'bounded batch');
multi.put('t31',99);step(2);ok(b2.length===2&&b2[1].length===16&&b2[1][15][1]===99,'same window drain');
ok(t2.size===0,'idle after drain');multi.destroy();
const store=new BridgeStore(()=>now);
ok(store.put('t',{seq:1,state:'running'}),'start');
ok(!store.put('t',{seq:1,state:'running'}),'duplicate');
ok(store.put('t',{seq:2,state:'completed'}),'terminal');
ok(!store.put('t',{seq:3,state:'running'}),'no resurrection');
const r={viewId:'bridge:1',type:'download',title:'secret',state:'running',progress:{done:2,total:4}};
ok(projectBridgeDownload(r,{visible:true}).title==='浏览器下载','default redact');
ok(projectBridgeDownload(r,{visible:true,sensitive:true,sharing:true})===null,'sharing');
ok(projectBridgeDownload(r,{visible:true,locked:true})===null,'lock');
ok(projectBridgeDownload({...r,progress:{done:4,total:null}},{visible:true}).progress===undefined,'unknown total');
print('LB_SCHEDULER_OK');

let tick=0,serial3=0,queue3=new Map(),processed=[];
const measured=new BridgeScheduler({clock:()=>tick,interval:500,maxPending:32,
    schedule:(ms,cb)=>{queue3.set(++serial3,{ms,cb});return serial3;},cancel:id=>queue3.delete(id),
    flushItem:(k,v)=>{processed.push([k,v]);tick+=1.1;}});
for(let i=0;i<8;i++)measured.put('k'+i,i);
let [i3,t3]=[...queue3][0];queue3.delete(i3);t3.cb();
ok(processed.length===2&&queue3.size===1,'actual item processing time yields after budget');
measured.destroy();ok(queue3.size===0,'item scheduler cleanup');
