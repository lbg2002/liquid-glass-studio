import assert from 'node:assert/strict';
import {createWorker} from '../integrations/browser/chromium/worker.mjs';
import fs from 'node:fs';
const manifest=JSON.parse(fs.readFileSync(new URL('../integrations/browser/manifest.json',import.meta.url)));
assert.equal(manifest.manifest_version,3);
assert.deepEqual(manifest.permissions,['downloads','storage']);
assert.deepEqual(manifest.optional_permissions,['nativeMessaging']);
assert.equal(manifest.incognito,'not_allowed');
assert.equal(manifest.host_permissions,undefined);
const event=()=>{const s=new Set();return {s,addListener:f=>s.add(f),removeListener:f=>s.delete(f),emit:(...v)=>{for(const f of [...s])f(...v);}};};
const state={},change=event(),created=event(),changed=event(),erased=event(),removed=event(),messages=event();
let opens=0,disconnects=0,queries=0,permission=false,now=0,serial=0,ports=[],item;
const timers=new Map();
const api={
    storage:{onChanged:change,local:{get:async()=>({...state}),set:async v=>{
        const changes={};for(const [key,value] of Object.entries(v)){changes[key]={oldValue:state[key],newValue:value};state[key]=value;}change.emit(changes,'local');
    }}},
    permissions:{contains:async()=>permission,onRemoved:removed},
    downloads:{onCreated:created,onChanged:changed,onErased:erased,search:async()=>{queries++;return item?[item]:[];}},
    runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p,onMessage:messages,
        connectNative:()=>{opens++;const p={onMessage:event(),onDisconnect:event(),sent:[],postMessage(v){
            this.sent.push(v);queueMicrotask(()=>this.onMessage.emit(v.op==='pair'?{v:1,op:'paired',token:'a'.repeat(64),expiresAt:2000000000}:v.op==='connect'?{v:1,op:'connected',minIntervalMs:500,maxActive:32,features:['interval-v1']}:{v:1,op:'accepted',accepted:true,seq:v.data.seq}));
        },disconnect(){disconnects++;this.onDisconnect.emit();}};ports.push(p);return p;}}
};
const tick=async()=>{for(let i=0;i<40;i++)await Promise.resolve();};
const worker=createWorker(api,{clock:()=>now,schedule:(ms,fn)=>{timers.set(++serial,{due:now+ms,fn});return serial;},cancel:id=>timers.delete(id)});
const send=(op,extra={})=>new Promise(resolve=>{for(const f of messages.s)assert(f({op,...extra},{id:'test',url:api.runtime.getURL('chromium/options.html')},resolve));});
async function advance(ms){now+=ms;for(const [id,t] of [...timers])if(t.due<=now){timers.delete(id);await t.fn();}await tick();}
item={id:7,incognito:false,startTime:'2026-12-16T01:00:00Z',state:'in_progress',danger:'safe',bytesReceived:4,totalBytes:10,filename:'/private/name'};
created.emit(item);await tick();
assert.equal(opens,0);assert.equal(queries,0);assert.equal(timers.size,0);
permission=true;assert.equal((await send('enable')).ok,false);assert.equal(opens,0);
assert.deepEqual(await send('pair',{code:'b'.repeat(32)}),{ok:true});assert.equal(opens,1);assert.equal(disconnects,1);
assert.deepEqual(await send('enable'),{ok:true});assert.equal(opens,2);assert.equal(disconnects,2);assert.equal(ports.at(-1).sent[0].token,'a'.repeat(64));
assert.equal(state.liquidBridgeEnabled,true);assert.equal(timers.size,0);
created.emit(item);await tick();await advance(1);
assert.equal(opens,3);assert.equal(queries,1);
assert.equal(ports.at(-1).sent.at(-1).data.progress.total,10);
assert.deepEqual(ports.at(-1).sent[0].features,['interval-v1']);
const interval=minIntervalMs=>ports.at(-1).onMessage.emit({v:1,op:'interval',minIntervalMs});
const due=()=>{assert.equal(timers.size,1);return [...timers.values()][0].due;};
assert.equal(due(),501);
await advance(100);interval(2000);assert.equal(due(),2001);
await advance(500);assert.equal(queries,1);
interval(5000);assert.equal(due(),5001);
interval(1000);assert.equal(due(),1001);
await advance(100);interval(500);assert.equal(due(),702,'one overdue sample, no backlog');
await advance(1);assert.equal(queries,2);assert.equal(due(),1202);
assert.equal(ports.at(-1).sent.length,2,'no extra port messages on unchanged bytes');
interval(5000);
assert(!JSON.stringify(ports.at(-1).sent).includes('private'));
item={...item,state:'complete'};changed.emit({id:7,state:{current:'complete'}});await tick();await advance(1);
assert.equal(disconnects,3);assert.equal(timers.size,0);
await advance(60000);assert.equal(queries,3);assert.equal(opens,3);
item={...item,id:8,state:'in_progress'};created.emit(item);await tick();await advance(1);
assert.equal(opens,4);
assert.equal(due(),now+500,'fresh session does not retain old battery budget');
ports.at(-2).onMessage.emit({v:1,op:'interval',minIntervalMs:5000});assert.equal(due(),now+500);
ports.at(-1).onMessage.emit({v:1,op:'error',code:'REVOKED'});await tick();
assert.equal(state.liquidBridgeEnabled,false);assert.equal(timers.size,0);
assert.equal(state.liquidBridgeToken,null);
created.emit({...item,id:9});await tick();assert.equal(opens,4);
worker.dispose();assert.equal(created.s.size,0);assert.equal(messages.s.size,0);
console.log('LB_WORKER_OK');
