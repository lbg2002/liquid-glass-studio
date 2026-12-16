import {BridgeSessions} from '../extension/island/bridge/sessions.js';
import {bridgeProof} from '../extension/island/bridge/proof.js';
import GLib from 'gi://GLib';
function ok(v,m){if(!v)throw Error(m);}
let now=0,wall=100,n=0,interval=500,enabled=true,owner=':1.9',timerId=0;
const timers=new Map(),events=[],clears=[],updates=[];
const profile='a'.repeat(32),key='b'.repeat(64);
let grant={adapterId:'browser.chrome',profileRef:profile,key,generation:'c'.repeat(32),scopes:['downloads.read'],expiresAt:200};
const hex=bytes=>(++n).toString(16).padStart(bytes*2,'0');
const session=new BridgeSessions({clock:()=>now,wallClock:()=>wall,randomHex:hex,
    proof:bridgeProof,digest:v=>GLib.compute_checksum_for_data(GLib.ChecksumType.SHA256,new TextEncoder().encode(v)),
    grant:(a,p)=>a===grant?.adapterId&&p===grant?.profileRef?grant:null,
    owner:()=>owner,enabled:()=>enabled,interval:()=>interval,
    schedule:(delay,cb)=>{timers.set(++timerId,{at:now+delay,cb});return timerId;},cancel:id=>timers.delete(id),
    emit:(sender,e)=>events.push([sender,e]),invalidate:(...a)=>clears.push(a),
    accept:(sid,ref,v,terminal)=>{updates.push({sid,ref,v,terminal});return true;}});
const req=(sender,op,fields)=>session.request(sender,JSON.stringify({v:1,op,requestId:hex(16),...fields}));
function advance(to){now=to;for(const [id,t] of [...timers])if(t.at<=now){timers.delete(id);t.cb();}}
function hello(sender){return req(sender,'hello',{adapterId:'browser.chrome',profileRef:profile,clientNonce:hex(32)});}
function register(sender,h){return req(sender,'register',{challengeId:h.challengeId,clientProof:bridgeProof(key,'client',h),requestedScopes:['downloads.read']});}
ok(timers.size===0,'initial idle');
let h=hello(':1.1');ok(h.ok&&timers.size===1,'one challenge deadline');
advance(5001);ok(!register(':1.1',h).ok&&timers.size===0,'expired challenge no residual source');
ok(session.globalRequests.count===1&&session.ingress.count===1,'failed handshake stays charged');
h=hello(':1.1');let a=register(':1.1',h);ok(a.ok,'register');ok(session.matchingSessions().length===0,'read-only session cannot retain match evidence');
const fields={sessionId:a.sessionId,epoch:a.epoch,adapterId:'browser.chrome',appId:'google-chrome.desktop',
    activityId:'d.1',generation:1,seq:1,occurredAtMs:0,type:'download',state:'running',title:'PRIVATE',
    progress:null,actions:[],window:null,resourceRef:null,error:null,ttlMs:1000};
ok(req(':1.1','snapshot',fields).ok,'accepted');
ok(updates.length===1&&updates[0].v.title==='浏览器下载','redacted at gate');
ok(!req(':1.2','snapshot',fields).ok,'other sender denied');
interval=2000;session.revalidate();ok(!events.length,'legacy client gets no new signal');
advance(6002);ok(clears.some(x=>x.length===2),'task expires independently');
ok(!req(':1.1','snapshot',{...fields,seq:2}).ok,'expired task cannot resurrect');
grant={...grant,generation:'d'.repeat(32)};session.revalidate();
ok(session.status().sessions===0&&timers.size===0,'rotation clears source');
ok(events.length===1&&events[0][0]===':1.1','direct revoke');
advance(16000);
h=hello(':1.2');ok(h.ok,'fresh hello');
grant=null;session.revalidate();ok(session.status().challenges===0&&timers.size===0,'grant revoke during handshake');
grant={adapterId:'browser.chrome',profileRef:profile,key,generation:'e'.repeat(32),scopes:['downloads.read'],expiresAt:200};
advance(26001);h=hello(':1.3');advance(27001);a=register(':1.3',h);ok(a.ok,'new session');
ok(session.globalRequests.count===0&&session.ingress.count===1,'cross-window register cannot refund old hello');
req(':1.3','close',{sessionId:a.sessionId,epoch:a.epoch});
for(const adapterId of ['browser.chrome','browser.chromium','browser.edge','browser.firefox']){
    advance(now+10001);grant={...grant,adapterId};
    const sender=':1.'+(++n);
    h=req(sender,'hello',{adapterId,profileRef:profile,clientNonce:hex(32)});
    ok(h.features?.includes('interval-v1'),'download server advertises interval');
    interval=500;
    a=req(sender,'register',{challengeId:h.challengeId,clientProof:bridgeProof(key,'client',h),
        requestedScopes:['downloads.read'],features:['interval-v1']});
    ok(a.ok&&a.minIntervalMs===500&&a.scopes.join()==='downloads.read'&&a.features.join()==='interval-v1','no scope expansion');
    const before=events.length;
    interval=2000;session.revalidate();session.revalidate();
    const [dest,msg]=events.at(-1);
    ok(events.length===before+1&&dest===sender&&msg.type==='interval'&&msg.minIntervalMs===2000&&
        msg.sessionId===a.sessionId&&msg.epoch===a.epoch,'one event to the right owner');
    interval=1000;enabled=false;session.revalidate();
    ok(events.length===before+2&&events.at(-1)[1].type==='revoked'&&timers.size===0,'revoke before updating policy');
    enabled=true;
}
enabled=false;session.revalidate();ok(!session.status().enabled&&timers.size===0&&session.status().sessions===0,'disabled cleanup');
session.destroy();session.destroy();ok(timers.size===0,'idempotent destroy');
// A05: two normal progress samples at 500 ms fill the ordinary quota.
// Completion and orderly close still have to succeed in the same second.
for(const [count,start] of [[1,1001],[2,1001],[2,1]]){
    let at=0,finished=0;
    const grants=new Map(),clients=[],pending=new Set();
    const live=new BridgeSessions({
        clock:()=>at,wallClock:()=>100,randomHex:hex,proof:bridgeProof,interval:()=>500,
        digest:v=>GLib.compute_checksum_for_data(GLib.ChecksumType.SHA256,new TextEncoder().encode(v)),
        grant:(_adapter,p)=>grants.get(p),owner:()=>':1.9',
        schedule:()=>{pending.add(++timerId);return timerId;},cancel:id=>pending.delete(id),
        accept:(_sid,_ref,_record,terminal)=>{if(terminal)finished++;return true;}});
    for(let index=0;index<count;index++){
        const sender=':1.'+(20+index),profileRef=hex(16);
        grants.set(profileRef,{...grant,adapterId:fields.adapterId,profileRef});
        const send=(op,body)=>live.request(sender,JSON.stringify({v:1,requestId:hex(16),op,...body}));
        const challenge=send('hello',{adapterId:fields.adapterId,profileRef,clientNonce:hex(32)});
        const auth=send('register',{challengeId:challenge.challengeId,clientProof:bridgeProof(key,'client',challenge),
            requestedScopes:['downloads.read'],features:['interval-v1']});
        ok(auth.ok&&auth.maxActive===32&&auth.minIntervalMs===500,'active performance session');
        clients.push({send,identity:{sessionId:auth.sessionId,epoch:auth.epoch}});
    }
    // Both a fresh window and the first window including both handshakes.
    for(const [seq,offset] of [[1,0],[2,500],[3,700]]){
        at=start+offset;
        for(const {send,identity} of clients)for(let id=1;id<=32;id++){
            const end=seq===3;
            const body={...fields,...identity,activityId:'d.'+id+'.100',requestId:hex(16),
                seq,occurredAtMs:at,state:end?'completed':'running',ttlMs:30000};
            if(count===1&&end&&id===1){
                ok(send('snapshot',{...body,state:'running'}).error?.code==='RATE_LIMIT','ordinary limit unchanged');
                ok(send('end',{...body,activityId:'d.33.100'}).error?.code==='RATE_LIMIT','no new task on reserve');
            }
            const response=send(end?'end':'snapshot',body);
            if(count===1&&end&&id===1)
                ok(send('end',body).taskRef===response.taskRef,'same request returns cached completion');
            ok(response.ok&&response.accepted&&response.seq===seq,'sample '+seq+' failed: '+response.error?.code);
        }
        ok(live.status().active===(seq===3?0:count*32),'active task count');
    }
    ok(finished===count*32,'exactly one completion per registered task');
    for(const {send,identity} of clients)ok(send('close',identity).ok,'orderly close');
    ok(!live.status().sessions&&!pending.size,'no live session or source after completion');
    if(start===1){
        ok(live.globalRequests.count===128,'ordinary window at its exact limit');
        ok(live.ingress.count===198&&live.ingress.limit===200,'four handshake frames counted at ingress');
    }
    live.destroy();
}
print('LB_SESSIONS_OK');
