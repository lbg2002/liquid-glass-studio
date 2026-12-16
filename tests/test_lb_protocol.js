import {decodeFrame,parseRequest,proofInput,fixedProofEqual,validateProgress} from '../extension/island/bridge/protocol.js';
import {bridgeProof} from '../extension/island/bridge/proof.js';
function ok(v,m){if(!v)throw Error(m);}
function reject(fn){let failed=false;try{fn();}catch{failed=true;}ok(failed,'invalid accepted');}
for(const s of ['{"a":1,"a":2}','{"a":1,"\\u0061":2}','{"__proto__":{}}','[1,]','{"x":1e999}','null true','[[[[[[[[0]]]]]]]]','"'+'中'.repeat(6000)+'"'])reject(()=>decodeFrame(s));
ok(decodeFrame('{"s":"a\\"b","v":[true,false,null,-1.25e2]}').v[3]===-125,'strict grammar');
const fields={clientOwner:':1.42',serverOwner:':1.7',adapterId:'browser.chrome',profileRef:'p01',grantGeneration:'a'.repeat(32),challengeId:'b'.repeat(32),clientNonce:'c'.repeat(64),serverNonce:'d'.repeat(64)};
const key=Array.from({length:32},(_,i)=>i.toString(16).padStart(2,'0')).join('');
const expected='2debcb227ebc20a1721a1ce8c844e110d4f36c74c7359dd2838e9070f4f49362';
ok(bridgeProof(key,'server',fields)===expected,'server proof vector');
ok(bridgeProof(key,'client',fields)==='c48a49cf000788dde37f9873ce297663723465b08df75934e4f84c17391d5541','client proof vector');
ok(!fixedProofEqual(expected,bridgeProof(key,'server',{...fields,clientOwner:':1.43'})),'owner bound');
ok(!fixedProofEqual(expected,bridgeProof(key,'server',{...fields,clientNonce:'e'.repeat(64)})),'nonce bound');
reject(()=>proofInput('server',{...fields,profileRef:'x|y'}));
const hello={v:1,op:'hello',requestId:'0'.repeat(32),adapterId:'browser.chrome',profileRef:'1'.repeat(32),clientNonce:'2'.repeat(64)};
ok(parseRequest(JSON.stringify(hello)).op==='hello','hello');
reject(()=>parseRequest(JSON.stringify({...hello,extra:true})));
reject(()=>parseRequest(JSON.stringify({...hello,v:2})));
const register={v:1,op:'register',requestId:hello.requestId,challengeId:fields.challengeId,clientProof:expected,requestedScopes:['downloads.read']};
ok(parseRequest(JSON.stringify({...register,features:['match-v1','interval-v1']})).features.length===2,'independent features');
for(const features of [['interval-v1','interval-v1'],['unknown'],['match-v1',null],'interval-v1'])
    reject(()=>parseRequest(JSON.stringify({...register,features})));
const snapshot={v:1,op:'snapshot',requestId:'0'.repeat(32),sessionId:'1'.repeat(32),epoch:1,adapterId:'browser.chrome',appId:'google-chrome.desktop',activityId:'d.1',generation:1,seq:1,occurredAtMs:0,type:'download',state:'running',title:'浏览器下载',progress:{unit:'bytes',done:1,total:2,ratePerSec:null,rateSource:null,etaMs:null,etaSource:null},actions:[],window:null,resourceRef:null,error:null,ttlMs:30000};
ok(parseRequest(JSON.stringify(snapshot)).progress.total===2,'readonly snapshot');
reject(()=>parseRequest(JSON.stringify({...snapshot,actions:['cancel']})));
reject(()=>parseRequest(JSON.stringify({...snapshot,title:'x\u202ey'})));
reject(()=>validateProgress({...snapshot.progress,total:0}));
reject(()=>validateProgress({...snapshot.progress,ratePerSec:3}));
print('LB_PROTOCOL_OK');
