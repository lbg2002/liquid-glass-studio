import assert from 'node:assert/strict';
import {PagePort} from '../integrations/browser/share/pagePort.mjs';
const frames=[],ports=[];
function event(){const listeners=[];return {addListener(fn){listeners.push(fn);},fire(v){for(const fn of listeners)fn(v);}};}
const api={runtime:{connectNative(name){
    assert.equal(name,'io.github.lbg2002.liquid_page');
    const p={onMessage:event(),onDisconnect:event(),closed:false,postMessage(v){frames.push(v);},disconnect(){if(!this.closed){this.closed=true;this.onDisconnect.fire();}}};
    ports.push(p);return p;
}}};
let p=new PagePort(api);
let promise=p.pair('a'.repeat(32));
assert.equal(frames.at(-1).op,'pair');
ports.at(-1).onMessage.fire({v:1,op:'paired',token:'b'.repeat(64),expiresAt:123});
assert.deepEqual(await promise,{token:'b'.repeat(64),expiresAt:123});assert(ports.at(-1).closed);
p=new PagePort(api);
promise=p.connect('b'.repeat(64));
ports.at(-1).onMessage.fire({v:1,op:'connected',minIntervalMs:2000,maxActive:32});await promise;
promise=p.share({title:'Paper',origin:'https://example.org',ttlMs:1000,secret:'not sent'});
assert.deepEqual(frames.at(-1),{v:1,op:'page-preview',data:{title:'Paper',origin:'https://example.org',ttlMs:1000}});
ports.at(-1).onMessage.fire({v:1,op:'page-accepted',expiresInMs:1000});
assert.equal(await promise,1000);await assert.rejects(p.share({title:'Again',origin:'https://example.org',ttlMs:1000}));
p.close();assert(ports.at(-1).closed);
p=new PagePort(api,{timeout:25});await assert.rejects(p.connect('b'.repeat(64)));assert(ports.at(-1).closed);
console.log('LB_PAGE_PORT_OK');
