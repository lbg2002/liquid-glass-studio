import assert from 'node:assert/strict';
import {normalizeDownload,DownloadCollector} from '../integrations/browser/shared/downloads.mjs';
import {bindDownloadEvents} from '../integrations/browser/chromium/events.mjs';
const t='2026-12-16T01:00:00.000Z';
const base={id:7,startTime:t,incognito:false,state:'in_progress',danger:'safe',paused:false,bytesReceived:4*1048576,totalBytes:10*1048576,filename:'/private/secret.iso',url:'https://private.invalid/',fileSize:99};
const a=normalizeDownload(base,null,{now:1000,wall:0});
assert.equal(a.data.progress.ratePerSec,null);
const b=normalizeDownload({...base,bytesReceived:6*1048576},a.sample,{now:3000,wall:0});
assert.equal(b.data.progress.done,6*1048576);
assert.equal(b.data.progress.ratePerSec,1048576);
assert.equal(b.data.progress.etaMs,4000);
assert.equal(b.data.progress.etaSource,'derived');
assert(!JSON.stringify(b).includes('private'));
assert.equal(normalizeDownload({...base,totalBytes:-1}).data.progress.total,null);
assert.equal(normalizeDownload({...base,totalBytes:1}).data.progress.total,null);
assert.equal(normalizeDownload({...base,bytesReceived:-1}).data.progress.total,null);
assert.equal(normalizeDownload({...base,paused:true},b.sample,{now:5000}).data.progress.ratePerSec,null);
assert.equal(normalizeDownload({...base,bytesReceived:2},b.sample,{now:5000}).data.progress.ratePerSec,null);
assert.equal(normalizeDownload({...base,state:'interrupted',error:'USER_CANCELED'}).data.state,'cancelled');
assert.equal(normalizeDownload({...base,state:'interrupted',error:'FILE_NO_SPACE'}).data.error.code,'NO_SPACE');
assert.equal(normalizeDownload({...base,state:'complete',danger:'unknown'}).terminal,false);
assert.equal(normalizeDownload({...base,incognito:true}),null);
assert.equal(normalizeDownload({...base,startTime:'not-time'}),null);
let now=0,serial=0,queries=[],sent=[],idle=0,items=new Map([[7,base]]);
const timers=new Map();
const collector=new DownloadCollector({
    query:async q=>{queries.push(q);return q.id===undefined?[...items.values()]:items.has(q.id)?[items.get(q.id)]:[];},
    publish:async v=>{sent.push(v);return {accepted:true,seq:v.seq};},
    clock:()=>now,wallClock:()=>0,interval:2000,
    schedule:(ms,fn)=>{timers.set(++serial,{due:now+ms,fn});return serial;},
    cancel:id=>timers.delete(id),onIdle:()=>idle++
});
async function advance(ms){
    now+=ms;
    for(const [id,t] of [...timers])if(t.due<=now){timers.delete(id);await t.fn();}
}
collector.start();
assert.equal(timers.size,0);
collector.hint(7,'created');collector.hint(7,'changed');
assert.equal(timers.size,1);
await advance(1);
assert.equal(queries.length,1);
assert.equal(sent.length,1);
items.set(7,{...base,paused:true});
collector.hint(7);
await advance(1);
assert.equal(sent.at(-1).state,'paused');
assert.equal(timers.size,0);
assert.equal(idle,1);
await advance(20000);
assert.equal(queries.length,2);
items.set(7,{...base,bytesReceived:5*1048576});
collector.hint(7);await advance(1);
assert.equal(sent.at(-1).state,'running');
assert.equal(timers.size,1);
items.set(7,{...base,state:'complete'});
collector.hint(7);await advance(1);
assert.equal(sent.at(-1).state,'completed');
assert.equal(timers.size,0);
collector.hint(7);await advance(1);
assert.equal(sent.filter(x=>x.state==='completed').length,1);
collector.stop();
assert.equal(collector.records.size,0);
assert.equal(timers.size,0);
assert.equal(collector.hint(7),false);
const listeners=()=>{const f=new Set();return {f,addListener:v=>f.add(v),removeListener:v=>f.delete(v)};};
const api={onCreated:listeners(),onChanged:listeners(),onErased:listeners()};
let hints=0,stops=0;
const dispose=bindDownloadEvents(api,{hint:()=>hints++,forget:()=>{},stop:()=>stops++},async()=>false);
for(const f of api.onCreated.f)f(base);
await new Promise(r=>setImmediate(r));
assert.equal(hints,0);
dispose();assert.equal(stops,1);
assert.equal(api.onCreated.f.size,0);assert.equal(api.onChanged.f.size,0);
console.log('LB_BROWSER_MODEL_OK');
