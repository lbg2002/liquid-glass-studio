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
console.log('LB_NATIVE_PORT_OK');
