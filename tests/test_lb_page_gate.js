import {BridgeSessions} from '../extension/island/bridge/sessions.js';
import {ShadowChannel} from '../extension/island/bridge/shadowChannel.js';
import {bridgeProof} from '../extension/island/bridge/proof.js';
import {decodeGrantSnapshot} from '../extension/island/bridge/grantCache.js';
function ok(v,m){if(!v)throw Error(m);}
let now=0,n=0,serial=0,allow=false;
const timers=new Map(),received=[],invalid=[];
const profile='aa'.repeat(16),pageProfile='bb'.repeat(16),key='cc'.repeat(32);
const grant=(adapter,ref,scopes)=>({v:1,adapterId:adapter,profileRef:ref,key,generation:'dd'.repeat(16),scopes,expiresAt:1000});
const browser=grant('browser.chrome',profile,['downloads.read']),page=grant('page.chrome',pageProfile,['pages.preview']);
const hex=bytes=>(++n).toString(16).padStart(bytes*2,'0');
const gate=new BridgeSessions({clock:()=>now,wallClock:()=>100,randomHex:hex,proof:bridgeProof,digest:x=>x,
    grant:(a,p)=>[browser,page].find(g=>g.adapterId===a&&g.profileRef===p),owner:()=>':1.9',
    schedule:(ms,cb)=>{timers.set(++serial,{until:now+ms,cb});return serial;},cancel:id=>timers.delete(id),
    allowPage:()=>allow,acceptPage:(s,r,data)=>{received.push(data);return true;},invalidate:(...a)=>invalid.push(a)});
const req=(sender,op,fields)=>gate.request(sender,JSON.stringify({v:1,op,requestId:hex(16),...fields}));
function connect(sender,g,scopes){
    const h=req(sender,'hello',{adapterId:g.adapterId,profileRef:g.profileRef,clientNonce:hex(32)});
    ok(h.ok,'hello');
    return req(sender,'register',{challengeId:h.challengeId,clientProof:bridgeProof(key,'client',h),requestedScopes:scopes});
}
const fields={title:'Paper',origin:'https://example.org',ttlMs:15000};
const lease=(sender,s,more={})=>req(sender,'page-preview',{sessionId:s.sessionId,epoch:s.epoch,...fields,...more});
let s=connect(':1.1',browser,['downloads.read','pages.preview']);ok(s.ok&&s.scopes.join()==='downloads.read','no inherited scope');
ok(lease(':1.1',s).error.code==='FORBIDDEN','download cannot share');
req(':1.1','close',{sessionId:s.sessionId,epoch:s.epoch});
s=connect(':1.2',page,['pages.preview']);ok(!s.ok,'default disabled');
allow=true;s=connect(':1.2',page,['pages.preview']);ok(s.ok,'explicit page scope');
ok(lease(':1.3',s).error.code==='FORBIDDEN','sender bound');
for(const origin of ['file:///tmp/a','https://u:p@example.org','https://example.org/a','https://example.org?token=x','https://example.org#secret','https://example.org:99999'])
    ok(lease(':1.2',s,{origin}).error.code==='INVALID','unsafe origin');
ok(lease(':1.2',s,{ttlMs:15001}).error.code==='INVALID','bounded TTL');
ok(lease(':1.2',s).ok&&received.length===1,'accepted explicit page lease');
ok(!lease(':1.2',s).ok,'no extension');
ok(received[0].origin==='https://example.org'&&!Object.hasOwn(received[0],'actions'),'display-only');
now=15001;
for(const [id,t] of [...timers])if(t.until<=now){timers.delete(id);t.cb();}
ok(gate.status().sessions===0&&timers.size===0&&invalid.length>0,'expiry cleanup');
s=connect(':1.4',page,['pages.preview']);ok(s.ok&&lease(':1.4',s).ok,'new gesture session');
allow=false;gate.revalidate();ok(gate.status().sessions===0&&timers.size===0,'disable revokes');
ok(decodeGrantSnapshot(JSON.stringify({v:1,grants:[page]}),new Set(['page.chrome']),100).size===1,'page grant schema');
let rejected=false;try{decodeGrantSnapshot(JSON.stringify({v:1,grants:[{...browser,scopes:['pages.preview']}]}),new Set(['browser.chrome']),100);}catch{rejected=true;}
ok(rejected,'cross scope cache denied');
gate.destroy();

// Isolate projection policy from grant filesystem I/O. The production channel
// must forget the old preview and deny new ones even between UI recomputes.
const channel=new ShadowChannel({helper:'/unused',owner:()=>':1.9',emit:()=>{}});
channel.grants.configure=()=>{};
const configure=()=>channel.configure(['page.chrome'],2000,['page.chrome']);
configure();
const accept=()=>channel.sessions.acceptPage('s','r',{...fields,viewId:'page:r'});
ok(channel.sessions.allowPage('page.chrome')&&accept()&&channel.cards().length===1,'visible preview');
channel.setSharing(true);
ok(channel.pages.size===0&&!channel.cards().length,'cleared before next render');
configure();
ok(!channel.sessions.allowPage('page.chrome')&&!accept(),'sharing blocks previews through reconfigure');
channel.setSharing(false);
ok(!channel.cards().length&&channel.sessions.allowPage('page.chrome'),'old preview cannot return');
ok(accept()&&channel.cards().length===1,'new preview after sharing');
channel.destroy();
print('LB_PAGE_GATE_OK');
