import {BridgeSessions} from '../extension/island/bridge/sessions.js';
import {bridgeProof} from '../extension/island/bridge/proof.js';
import GLib from 'gi://GLib';
function ok(v,m){if(!v)throw Error(m);}
let n=0,allow=false,scopes=['downloads.read','downloads.match'],received=[];
const key='ab'.repeat(32),profile='cd'.repeat(16),generation='ef'.repeat(16);
const hex=bytes=>(++n).toString(16).padStart(bytes*2,'0');
const gate=new BridgeSessions({clock:()=>0,wallClock:()=>100,randomHex:hex,proof:bridgeProof,digest:s=>s,
    grant:()=>({adapterId:'browser.chrome',profileRef:profile,key,generation,scopes,expiresAt:200}),
    owner:()=>':1.9',schedule:()=>1,cancel:()=>{},allowMatch:()=>allow,
    accept:(_s,_r,record)=>{received.push(record);return true;}});
const req=(sender,op,fields)=>gate.request(sender,JSON.stringify({v:1,op,requestId:hex(16),...fields}));
function connect(sender){
    const h=req(sender,'hello',{adapterId:'browser.chrome',profileRef:profile,clientNonce:hex(32)});
    return req(sender,'register',{challengeId:h.challengeId,clientProof:bridgeProof(key,'client',h),requestedScopes:['downloads.read','downloads.match'],features:['match-v1']});
}
function snapshot(sender,s,tag){
    return req(sender,'snapshot',{sessionId:s.sessionId,epoch:s.epoch,adapterId:'browser.chrome',appId:'google-chrome.desktop',
        activityId:'d.1',generation:1,seq:1,occurredAtMs:0,type:'download',state:'running',title:'redacted',progress:null,
        actions:[],window:null,resourceRef:null,error:null,ttlMs:30000,matchTag:tag});
}
let s=connect(':1.1');ok(s.ok&&s.features.length===0,'server disabled');
ok(snapshot(':1.1',s,'a'.repeat(64)).error.code==='FORBIDDEN','unnegotiated field denied');
req(':1.1','close',{sessionId:s.sessionId,epoch:s.epoch});
allow=true;scopes=['downloads.read'];s=connect(':1.2');ok(s.ok&&s.features.length===0,'missing grant denied');
req(':1.2','close',{sessionId:s.sessionId,epoch:s.epoch});
scopes=['downloads.read','downloads.match'];s=connect(':1.3');ok(s.ok&&s.features[0]==='match-v1','intersection');ok(gate.matchingSessions()[0]===s.sessionId,'only negotiated live matching session enables evidence');
ok(snapshot(':1.3',s,'bad').error.code==='INVALID','bad tag');
ok(snapshot(':1.3',s,'a'.repeat(64)).ok&&received[0].matchTag==='a'.repeat(64),'tag accepted');
allow=false;gate.revalidate();ok(gate.status().sessions===0&&gate.matchingSessions().length===0,'feature removal revokes and drops matching evidence');
gate.destroy();print('LB_MATCH_FEATURE_OK');
