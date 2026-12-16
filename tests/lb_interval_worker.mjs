// Paired-host test driver. stdin/stdout stand in for a browser NativePort.
// No browser profile, user grant, real downloads or wall-clock sampling.
import assert from 'node:assert/strict';
import {createInterface} from 'node:readline';
import {createWorker} from '../integrations/browser/chromium/worker.mjs';

function event(){
    const s=new Set();
    return {addListener:f=>s.add(f),removeListener:f=>s.delete(f),emit:v=>{for(const f of s)f(v);}};
}
const input=createInterface({input:process.stdin});
const lines=input[Symbol.asyncIterator]();
const {token}=JSON.parse((await lines.next()).value);
let time=0,serial=0,queries=0,opens=0,closed=0,complete=false,updated;
const timers=new Map(),created=event(),changed=event();
const policy=new Promise(resolve=>{updated=resolve;});
const port={onMessage:event(),onDisconnect:event(),
    postMessage:v=>console.log(JSON.stringify(v)),disconnect:()=>{closed++;input.close();process.stdin.pause();}};
const run=async()=>{
    for await(const line of lines){
        const msg=JSON.parse(line);
        port.onMessage.emit(msg);
        if(msg.op==='interval')updated();
    }
};
const receiving=run();
const worker=createWorker({
    storage:{onChanged:event(),local:{get:async()=>({liquidBridgeEnabled:true,liquidBridgeToken:token}),
        set:async()=>{throw Error('unexpected disable');}}},
    permissions:{contains:async()=>true,onRemoved:event()},
    downloads:{onCreated:created,onChanged:changed,onErased:event(),search:async({id})=>{
        queries++;
        return [{id,incognito:false,startTime:'2026-12-16T01:00:00Z',danger:'safe',
            state:complete?'complete':'in_progress',bytesReceived:4,totalBytes:10}];
    }},
    runtime:{id:'fixture',onMessage:event(),connectNative:()=>{opens++;return port;}}
},{clock:()=>time,schedule:(ms,fn)=>{timers.set(++serial,{due:time+ms,fn});return serial;},cancel:id=>timers.delete(id)});
async function advance(to){
    await new Promise(resolve=>setImmediate(resolve));
    time=to;
    for(const [id,t] of [...timers])if(t.due<=time){timers.delete(id);await t.fn();}
}
for(const id of [1,2])created.emit({id,incognito:false});
await advance(1);
await policy;
assert.equal(timers.size,1);
assert.equal([...timers.values()][0].due,2001);
await advance(501);assert.equal(queries,2,'old AC deadline cancelled');
await advance(2001);assert.equal(queries,4,'one battery sample for each download');
complete=true;
for(const id of [1,2])changed.emit({id,state:{current:'complete'}});
await advance(2002);
assert.equal(queries,6);assert.equal(opens,1);assert.equal(closed,1);
assert.equal(timers.size,0);worker.dispose();
await receiving;
