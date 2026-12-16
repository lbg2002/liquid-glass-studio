import {BridgeSessions} from '../extension/island/bridge/sessions.js';
import {bridgeProof} from '../extension/island/bridge/proof.js';
import GLib from 'gi://GLib';
function ok(v,m){if(!v)throw Error(m);}
let now=0,wall=100,n=0,enabled=true,owner=':1.9',timerId=0;
const timers=new Map(),events=[],clears=[],updates=[];
const profile='a'.repeat(32),key='b'.repeat(64);
let grant={adapterId:'browser.chrome',profileRef:profile,key,generation:'c'.repeat(32),scopes:['downloads.read'],expiresAt:200};
const hex=bytes=>(++n).toString(16).padStart(bytes*2,'0');
const session=new BridgeSessions({clock:()=>now,wallClock:()=>wall,randomHex:hex,
    proof:bridgeProof,digest:v=>GLib.compute_checksum_for_data(GLib.ChecksumType.SHA256,new TextEncoder().encode(v)),
    grant:(a,p)=>a===grant?.adapterId&&p===grant?.profileRef?grant:null,
    owner:()=>owner,enabled:()=>enabled,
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
h=hello(':1.1');let a=register(':1.1',h);ok(a.ok,'register');ok(session.matchingSessions().length===0,'read-only session cannot retain match evidence');
const fields={sessionId:a.sessionId,epoch:a.epoch,adapterId:'browser.chrome',appId:'google-chrome.desktop',
    activityId:'d.1',generation:1,seq:1,occurredAtMs:0,type:'download',state:'running',title:'PRIVATE',
    progress:null,actions:[],window:null,resourceRef:null,error:null,ttlMs:1000};
ok(req(':1.1','snapshot',fields).ok,'accepted');
ok(updates.length===1&&updates[0].v.title==='浏览器下载','redacted at gate');
ok(!req(':1.2','snapshot',fields).ok,'other sender denied');
advance(6002);ok(clears.some(x=>x.length===2),'task expires independently');
ok(!req(':1.1','snapshot',{...fields,seq:2}).ok,'expired task cannot resurrect');
grant={...grant,generation:'d'.repeat(32)};session.revalidate();
ok(session.status().sessions===0&&timers.size===0,'rotation clears source');
ok(events.length===1&&events[0][0]===':1.1','direct revoke');
advance(16000);
h=hello(':1.2');ok(h.ok,'fresh hello');
grant=null;session.revalidate();ok(session.status().challenges===0&&timers.size===0,'grant revoke during handshake');
grant={adapterId:'browser.chrome',profileRef:profile,key,generation:'e'.repeat(32),scopes:['downloads.read'],expiresAt:200};
advance(26001);h=hello(':1.3');a=register(':1.3',h);ok(a.ok,'new session');
enabled=false;session.revalidate();ok(!session.status().enabled&&timers.size===0&&session.status().sessions===0,'disabled cleanup');
session.destroy();session.destroy();ok(timers.size===0,'idempotent destroy');
print('LB_SESSIONS_OK');
