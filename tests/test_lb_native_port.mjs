import assert from 'node:assert/strict';
import {NativePort,HOST} from '../integrations/browser/shared/nativePort.mjs';
const events=()=>{const s=new Set();return {s,addListener:f=>s.add(f),removeListener:f=>s.delete(f),emit:v=>{for(const f of [...s])f(v);}};};
let opens=0,lost=[],timers=new Map(),serial=0,raw;
const client=new NativePort({
    connect:name=>{assert.equal(name,HOST);opens++;return raw={onMessage:events(),onDisconnect:events(),sent:[],postMessage(v){this.sent.push(v);},disconnect(){this.onDisconnect.emit();}};},
    schedule:(ms,fn)=>{timers.set(++serial,{ms,fn});return serial;},cancel:id=>timers.delete(id),onLost:e=>lost.push(e)
});
const tick=async()=>{for(let i=0;i<10;i++)await Promise.resolve();};
assert.equal(opens,0);
const p=client.ensure(),p2=client.ensure();
assert.equal(opens,1);assert.deepEqual(raw.sent,[{v:1,op:'connect'}]);
raw.onMessage.emit({v:1,op:'connected',minIntervalMs:2000,maxActive:32});
assert.deepEqual(await p,{minIntervalMs:2000,maxActive:32});await p2;
assert.equal(timers.size,0);
const req=client.publish({seq:1});await tick();
assert.equal(raw.sent.at(-1).op,'snapshot');
raw.onMessage.emit({v:1,op:'accepted',accepted:true,seq:1});
assert.deepEqual(await req,{accepted:true,seq:1});
assert.equal(opens,1);assert.equal(timers.size,0);
const wrong=client.publish({seq:2});await tick();
raw.onMessage.emit({v:1,op:'accepted',accepted:true,seq:3});
await assert.rejects(wrong,/INVALID/);assert.deepEqual(lost,['INVALID']);
assert.equal(timers.size,0);assert.equal(raw.onMessage.s.size,0);
const timeout=client.ensure();assert.equal(opens,2);
[...timers.values()][0].fn();
await assert.rejects(timeout,/TIMEOUT/);assert.equal(timers.size,0);
const revoke=client.ensure();
raw.onMessage.emit({v:1,op:'error',code:'REVOKED'});await assert.rejects(revoke,/REVOKED/);
assert.equal(opens,3);assert.equal(timers.size,0);
const close=client.ensure();client.close();await assert.rejects(close,/CLOSED/);
assert.equal(timers.size,0);assert.equal(raw.onDisconnect.s.size,0);
assert.deepEqual(lost,['INVALID','TIMEOUT','REVOKED']);
const updates=[];
client.credential=()=>'a'.repeat(64);
client.onInterval=ms=>updates.push(ms);
const connected={v:1,op:'connected',minIntervalMs:500,maxActive:32};
const signal=ms=>({v:1,op:'interval',minIntervalMs:ms});
const next=client.ensure();
assert.deepEqual(raw.sent[0].features,['interval-v1']);
raw.onMessage.emit({...connected,features:['match-v1','interval-v1']});
raw.onMessage.emit(signal(2000));
assert.equal((await next).minIntervalMs,2000);
const pending=client.publish({seq:1});await tick();
raw.onMessage.emit(signal(5000));assert.equal(timers.size,1);
raw.onMessage.emit({v:1,op:'accepted',accepted:true,seq:1});
assert.deepEqual(await pending,{accepted:true,seq:1});
assert.deepEqual(updates,[2000,5000]);
assert.equal((await client.ensure()).minIntervalMs,5000);
const stale=[...raw.onMessage.s][0];client.close();
for(const features of [['interval-v1','interval-v1'],['unknown']]){
    const invalid=client.ensure();raw.onMessage.emit({...connected,features});
    await assert.rejects(invalid,/INVALID/);
}
for(const frame of [signal(499),signal(501),signal('500'),{...signal(500),extra:true}]){
    const connect=client.ensure();raw.onMessage.emit({...connected,features:['interval-v1']});await connect;
    const count=lost.length;raw.onMessage.emit(frame);
    assert.equal(lost.length,count+1);assert.equal(lost.at(-1),'INVALID');
}
const legacy=client.ensure();raw.onMessage.emit(connected);await legacy;
stale(signal(1000));assert.equal((await client.ensure()).minIntervalMs,500);
raw.onMessage.emit(signal(1000));assert.equal(client.port,null);
assert.deepEqual(updates,[2000,5000]);assert.equal(timers.size,0);
console.log('LB_NATIVE_PORT_OK');
