// Read-only session gate. Dependencies are trusted, cached and local.
// No production grant loader is installed by this module.
import {parseRequest,ProtocolError,HEX32,HEX64,fixedProofEqual} from './protocol.js';

const APPS=Object.freeze({'browser.chrome':'google-chrome.desktop','browser.chromium':'chromium.desktop','browser.edge':'microsoft-edge.desktop','browser.firefox':'firefox.desktop'});
const OWNER=/^:[0-9]+\.[0-9]+$/;
const error=code=>({ok:false,error:{code}});
const MAX_TASKS=64,MAX_SESSIONS=8,MAX_PER_SESSION=32;
class WindowBudget {
    constructor(limit,window){this.limit=limit;this.window=window;this.start=-Infinity;this.count=0;}
    take(now){if(now-this.start>=this.window){this.start=now;this.count=0;}return this.count<this.limit&&(++this.count>0);}
}
export class BridgeSessions {
    constructor({clock,wallClock,randomHex,proof,digest,grant,owner,schedule,cancel,emit=()=>{},accept=()=>true,invalidate=()=>{},enabled=()=>true,interval=()=>2000,allowMatch=()=>false,deriveMatch=()=>null,allowPage=()=>false,acceptPage=()=>false,onSessionsChanged=()=>{}}) {
        Object.assign(this,{clock,wallClock,randomHex,proof,digest,grant,owner,schedule,cancel,emit,accept,invalidate,enabled,interval,allowMatch,deriveMatch,allowPage,acceptPage,onSessionsChanged});
        this.challenges=new Map();this.sessions=new Map();this.hellos=new Map();
        this.globalHello=new WindowBudget(8,10000);
        this.globalRequests=new WindowBudget(128,1000);
        // Same start as the ordinary window. All parses, including completed
        // handshakes, share the existing 128 + 64 + 8 hard ceiling.
        this.ingress=new WindowBudget(this.globalRequests.limit+MAX_TASKS+MAX_SESSIONS,1000);
        // One bounded tail per active task plus an orderly close per session.
        // Overflow parsing never spends a validated finalization credit.
        this.tailProbes=new WindowBudget(MAX_TASKS+MAX_SESSIONS,1000);
        this.tailCommits=new WindowBudget(MAX_TASKS+MAX_SESSIONS,1000);
        this.timer=null;this.deadline=null;this.epoch=0;this.closed=false;
    }
    _id(n){const id=this.randomHex(n);if(!(n===16?HEX32:HEX64).test(id))throw Error('entropy unavailable');return id;}
    _grant(adapter,profile){
        const g=this.grant(adapter,profile);
        if(!g||g.adapterId!==adapter||g.profileRef!==profile||typeof g.key!=='string'||!HEX64.test(g.key)||
           typeof g.generation!=='string'||!HEX32.test(g.generation)||!Number.isSafeInteger(g.expiresAt)||
           g.expiresAt<=this.wallClock()||!Array.isArray(g.scopes))return null;
        return g;
    }
    _current(s){
        const g=this._grant(s.adapterId,s.profileRef);
        return g&&g.generation===s.generation&&s.serverOwner===this.owner()&&s.scopes.every(v=>g.scopes.includes(v))&&(!s.features.includes('match-v1')||this.allowMatch(s.adapterId))&&(!s.scopes.includes('pages.preview')||this.allowPage(s.adapterId))?g:null;
    }
    _drop(s,reason,notify=false){
        this.sessions.delete(s.id);
        if(notify){try{this.emit(s.sender,{v:1,type:'revoked',sessionId:s.id,epoch:s.epoch,reason});}catch{}}
        try{this.invalidate(s.id,undefined,reason);}catch{}
        s.tasks.clear();s.tombs.clear();s.replay.clear();
        this.onSessionsChanged();
    }
    _prune(now){
        for(const [id,c] of this.challenges)if(c.until<=now||c.serverOwner!==this.owner())this.challenges.delete(id);
        for(const [sender,b] of this.hellos)if(now-b.start>=10000)this.hellos.delete(sender);
        for(const s of this.sessions.values()){
            if(s.until<=now||!this._current(s)){this._drop(s,'REVOKED',true);continue;}
            for(const [id,t] of s.tasks)if(t.until<=now){
                s.tasks.delete(id);
                if(!this._tomb(s,id,t))break;
                try{this.invalidate(s.id,t.ref);}catch{}
            }
            for(const [id,t] of s.tombs)if(t.until<=now)s.tombs.delete(id);
            if(!s.tasks.size&&s.idleUntil<=now)this._drop(s,'IDLE',true);
        }
    }
    _tomb(s,id,t){
        // Do not evict live tombstones to allow a late packet to resurrect a task.
        if(s.tombs.size>=128){this._drop(s,'LIMIT',true);return false;}
        s.tombs.set(id,{seq:t.seq,generation:t.generation,until:this.clock()+120000});return true;
    }
    _arm(){
        let at=Infinity;
        for(const c of this.challenges.values())at=Math.min(at,c.until);
        for(const s of this.sessions.values()){
            at=Math.min(at,s.until,s.tasks.size?Infinity:s.idleUntil);
            for(const t of s.tasks.values())at=Math.min(at,t.until);
            for(const t of s.tombs.values())at=Math.min(at,t.until);
        }
        if(at===this.deadline)return;
        if(this.timer!==null)this.cancel(this.timer);
        this.timer=null;this.deadline=null;
        if(!this.closed&&Number.isFinite(at)){
            this.deadline=at;
            this.timer=this.schedule(Math.max(1,Math.ceil(at-this.clock())),()=>{
                this.timer=null;this.deadline=null;this._prune(this.clock());this._arm();
            });
        }
    }
    request(sender,raw){
        if(this.closed)return error('DISABLED');
        if(!this.enabled()){this.revalidate();return error('DISABLED');}
        if(typeof sender!=='string'||!OWNER.test(sender)||!OWNER.test(this.owner()||''))return error('OWNER_GONE');
        const now=this.clock();
        // Rate-limit before parsing any untrusted frame; no unbounded sender map.
        const overflow=!this.globalRequests.take(now);
        if(overflow){
            // Only an existing unique owner can use an overflow parse slot.
            const live=[...this.sessions.values()].find(s=>s.sender===sender);
            if(!live||!live.tailProbes.take(now)||!this.tailProbes.take(now))return error('RATE_LIMIT');
        }
        // A sender rejected above cannot consume the reserved ingress slots.
        if(!this.ingress.take(now))return error('RATE_LIMIT');
        try{
            this._prune(now);
            const q=parseRequest(raw);
            const ending=q.op==='end'||q.op==='close';
            if(overflow&&!ending)return error('RATE_LIMIT');
            if(q.op==='hello')return this._hello(sender,q,now);
            if(q.op==='register')return this._register(sender,q,now);
            const s=this.sessions.get(q.sessionId);
            if(!s||s.sender!==sender||s.epoch!==q.epoch)return error('FORBIDDEN');
            if(!this._current(s)){this._drop(s,'REVOKED',true);return error('REVOKED');}
            const tailOnly=overflow||!s.budget.take(now);
            if(tailOnly&&!ending)return error('RATE_LIMIT');
            // Cache a digest and minimal response, not original private frames.
            const fingerprint=this.digest(raw);
            const old=s.replay.get(q.requestId);
            if(old)return old.fingerprint===fingerprint?{...old.result}:error('CONFLICT');
            if(tailOnly&&q.op==='end'&&!s.tasks.has(q.activityId))return error('RATE_LIMIT');
            let result;
            if(q.op==='close'){
                if(tailOnly&&!this._takeTail(s,now))return error('RATE_LIMIT');
                this._drop(s,'CLOSED');return {ok:true};
            }
            if(q.op==='status'){
                result=s.scopes.includes('bridge.inspect')?{ok:true,...this.status()}:error('FORBIDDEN');
            }else if(q.op==='page-preview'||q.op==='page-clear')result=this._page(s,q,now);
            else result=this._task(s,q,now,tailOnly);
            if(this.sessions.has(s.id)){
                if(s.replay.size>=128)s.replay.delete(s.replay.keys().next().value);
                s.replay.set(q.requestId,{fingerprint,result});
            }
            return result;
        }catch(e){return error(e instanceof ProtocolError?e.code:'INTERNAL');}
        finally{this._arm();}
    }
    _hello(sender,q,now){
        if(!this.globalHello.take(now))return error('RATE_LIMIT');
        if(!this.hellos.has(sender)){
            if(this.hellos.size>=8)return error('RATE_LIMIT');
            this.hellos.set(sender,new WindowBudget(2,10000));
        }
        if(!this.hellos.get(sender).take(now))return error('RATE_LIMIT');
        const g=this._grant(q.adapterId,q.profileRef);
        if(!g)return error('FORBIDDEN');
        if(this.challenges.size>=8)return error('LIMIT');
        const challengeId=this._id(16);
        if(this.challenges.has(challengeId))return error('INTERNAL');
        const fields={clientOwner:sender,serverOwner:this.owner(),adapterId:q.adapterId,profileRef:q.profileRef,
            grantGeneration:g.generation,challengeId,clientNonce:q.clientNonce,serverNonce:this._id(32)};
        const serverProof=this.proof(g.key,'server',fields);
        this.challenges.set(challengeId,{...fields,until:now+5000,requestWindow:this.globalRequests.start});
        return {ok:true,...fields,serverProof,expiresInMs:5000,
            ...(Object.hasOwn(APPS,q.adapterId)?{features:['interval-v1']}:{})};
    }
    _register(sender,q,now){
        const c=this.challenges.get(q.challengeId);
        if(!c||c.clientOwner!==sender)return error('FORBIDDEN');
        this.challenges.delete(q.challengeId); // Single use even for wrong proof.
        const g=this._grant(c.adapterId,c.profileRef);
        if(!g||g.generation!==c.grantGeneration||c.serverOwner!==this.owner()||c.until<=now||
           !fixedProofEqual(q.clientProof,this.proof(g.key,'client',c)))return error('FORBIDDEN');
        const match=Object.hasOwn(APPS,c.adapterId)&&this.allowMatch(c.adapterId)&&q.features?.includes('match-v1')&&q.requestedScopes.includes('downloads.read')&&q.requestedScopes.includes('downloads.match')&&g.scopes.includes('downloads.read')&&g.scopes.includes('downloads.match');
        const allowed=c.adapterId==='manager'?['bridge.inspect']:c.adapterId==='page.chrome'?(this.allowPage(c.adapterId)?['pages.preview']:[]):match?['downloads.read','downloads.match']:['downloads.read'];
        const scopes=q.requestedScopes.filter(x=>allowed.includes(x)&&g.scopes.includes(x));
        if(!scopes.length)return error('FORBIDDEN');
        if(this.sessions.size>=MAX_SESSIONS||[...this.sessions.values()].some(s=>s.profileRef===c.profileRef||s.sender===sender))return error('LIMIT');
        const id=this._id(16);if(this.sessions.has(id))return error('INTERNAL');
        const features=match?['match-v1']:[];
        if(scopes.includes('downloads.read')&&q.features?.includes('interval-v1'))features.push('interval-v1');
        const s={id,epoch:++this.epoch,sender,serverOwner:c.serverOwner,adapterId:c.adapterId,profileRef:c.profileRef,generation:g.generation,scopes,features,minIntervalMs:this.interval(),
            until:now+Math.max(0,(g.expiresAt-this.wallClock())*1000),idleUntil:now+10000,
            tasks:new Map(),tombs:new Map(),replay:new Map(),pageUsed:false,budget:new WindowBudget(64,1000),
            tailProbes:new WindowBudget(MAX_PER_SESSION+1,1000),tailCommits:new WindowBudget(MAX_PER_SESSION+1,1000)};
        this.sessions.set(id,s);
        // Only a successful download handshake can leave the progress count.
        // The challenge is single-use; never refund an earlier window's hello.
        // Neither ingress nor the independent hello limits are refunded.
        if(scopes.includes('downloads.read'))
            this.globalRequests.count-=c.requestWindow===this.globalRequests.start?2:1;
        this.onSessionsChanged();
        return {ok:true,sessionId:id,epoch:s.epoch,scopes:[...scopes],minIntervalMs:s.minIntervalMs,maxActive:MAX_PER_SESSION,maxFrameBytes:16384,...(Object.hasOwn(q,'features')?{features:[...s.features]}:{})};
    }
    _page(s,q,now){
        if(s.adapterId!=='page.chrome'||!s.scopes.includes('pages.preview')||!this.allowPage(s.adapterId))return error('FORBIDDEN');
        if(q.op==='page-clear'){this._drop(s,'CLOSED');return {ok:true};}
        // One user gesture per authenticated session. Cannot renew or silently
        // extend a lease. No arbitrary URL/action enters the presentation.
        if(s.pageUsed)return error('STALE');
        if([...this.sessions.values()].reduce((n,x)=>n+x.tasks.size,0)>=MAX_TASKS)return error('LIMIT');
        const ref=this._id(16);
        const ttl=Math.min(q.ttlMs,15000,Math.max(0,s.until-now));
        if(ttl<=0)return error('REVOKED');
        if(!this.acceptPage(s.id,ref,{viewId:'page:'+ref,adapterId:s.adapterId,title:q.title,origin:q.origin,ttlMs:ttl}))return error('BUSY');
        s.pageUsed=true;s.tasks.set('page',{ref,generation:1,seq:1,until:now+ttl});s.idleUntil=now+ttl;
        return {ok:true,accepted:true,taskRef:ref,expiresInMs:ttl};
    }
    _takeTail(s,now){return s.tailCommits.take(now)&&this.tailCommits.take(now);}
    _task(s,q,now,tailOnly){
        if(!s.scopes.includes('downloads.read')||q.adapterId!==s.adapterId||q.appId!==APPS[s.adapterId])return error('FORBIDDEN');
        if(Object.hasOwn(q,'matchTag')&&!s.features.includes('match-v1'))return error('FORBIDDEN');
        const id=q.activityId;
        const old=s.tasks.get(id),tomb=s.tombs.get(id);
        if(tomb||old&&(q.generation!==old.generation||q.seq<=old.seq)||!old&&q.generation!==1)return error('STALE');
        if(!old&&(s.tasks.size>=MAX_PER_SESSION||[...this.sessions.values()].reduce((n,x)=>n+x.tasks.size,0)>=MAX_TASKS))return error('LIMIT');
        const ref=old?.ref??this._id(16);
        const terminal=q.op==='end';
        // Scope, adapter, generation and sequence checks precede the reserve.
        if(tailOnly&&!(terminal&&old&&this._takeTail(s,now)))return error('RATE_LIMIT');
        if(terminal&&s.tombs.size>=128){this._drop(s,'LIMIT',true);return error('LIMIT');}
        // No private titles or controls escape this read-only shadow boundary.
        const record={viewId:'bridge:'+ref,adapterId:s.adapterId,type:'download',state:q.state,seq:q.seq,title:'浏览器下载',
            progress:q.progress,error:q.error,ttlMs:q.ttlMs,...(s.features.includes('match-v1')?{matchTag:q.matchTag??null,matchKey:this.deriveMatch(this._current(s)?.key,s.id),matchSession:s.id}:{})};
        if(!this.accept(s.id,ref,record,terminal))return error('BUSY');
        const task={ref,generation:q.generation,seq:q.seq,until:now+q.ttlMs};
        if(terminal){s.tasks.delete(id);this._tomb(s,id,task);}
        else s.tasks.set(id,task);
        s.idleUntil=now+(terminal?2000:10000);
        return {ok:true,accepted:true,seq:q.seq,taskRef:ref};
    }
    ownerGone(sender){
        for(const [id,c] of this.challenges)if(c.clientOwner===sender||c.serverOwner===sender)this.challenges.delete(id);
        for(const s of this.sessions.values())if(s.sender===sender||s.serverOwner===sender)this._drop(s,'OWNER_GONE');
        this.hellos.delete(sender);this._arm();
    }
    revalidate(){
        if(!this.enabled()){
            for(const session of this.sessions.values())this._drop(session,'DISABLED',true);
            this.challenges.clear();
        } else {
            for(const [id,c] of this.challenges){const g=this._grant(c.adapterId,c.profileRef);if(!g||g.generation!==c.grantGeneration)this.challenges.delete(id);}
            this._prune(this.clock());
            // ShadowChannel.configure has already updated the shared scheduler.
            // Push only changed policy, never on an independent clock or task ACK.
            const minIntervalMs=this.interval();
            for(const s of this.sessions.values()){
                if(!s.features.includes('interval-v1')||s.minIntervalMs===minIntervalMs)continue;
                s.minIntervalMs=minIntervalMs;
                try{this.emit(s.sender,{v:1,type:'interval',sessionId:s.id,epoch:s.epoch,minIntervalMs});}
                catch{this._drop(s,'UNAVAILABLE',true);}
            }
        }
        this._arm();
    }
    matchingSessions(){
        if(this.closed||!this.enabled())return [];
        const now=this.clock();
        return [...this.sessions.values()].filter(s=>s.until>now&&
            (s.tasks.size||s.idleUntil>now)&&s.features.includes('match-v1')&&
            s.scopes.includes('downloads.match')&&this._current(s)).map(s=>s.id);
    }
    status(){return {enabled:!this.closed&&this.enabled(),protocol:1,sessions:this.sessions.size,challenges:this.challenges.size,active:[...this.sessions.values()].reduce((n,s)=>n+s.tasks.size,0)};}
    destroy(){
        this.closed=true;
        for(const s of this.sessions.values())this._drop(s,'DISABLED',true);
        this.challenges.clear();this.hellos.clear();this._arm();
    }
}
