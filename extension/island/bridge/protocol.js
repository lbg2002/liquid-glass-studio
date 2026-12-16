// Bounded strict JSON and read-only handshake contract. No I/O or authority.
export const MAX_FRAME=16384;
export const HEX32=/^[0-9a-f]{32}$/;
export const HEX64=/^[0-9a-f]{64}$/;
const OWNER=/^:[0-9]+\.[0-9]+$/;
const TOKEN=/^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$/;
const FORBIDDEN=new Set(['__proto__','prototype','constructor']);
const OPS=new Set(['hello','register','snapshot','end','ack','close','status','page-preview','page-clear']);
const COMMON=['v','op','requestId'];
const SESSION=['sessionId','epoch'];
const TASK=['adapterId','appId','activityId','generation','seq','occurredAtMs','type','state','title','progress','actions','window','resourceRef','error','ttlMs'];
const SCOPES=new Set(['downloads.read','downloads.match','downloads.control','sensitive.show','notifications.show','files.reveal','files.open','transfer.add','transfer.auto','bridge.inspect','pages.preview']);
export class ProtocolError extends Error {constructor(code){super(code);this.code=code;}}
const invalid=()=>{throw new ProtocolError('INVALID');};
const safeInt=(n,min=0)=>Number.isSafeInteger(n)&&n>=min;
const obj=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const exact=(v,keys)=>obj(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));
const shortText=(v,max)=>typeof v==='string'&&Array.from(v).length<=max&&!/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069\ud800-\udfff]/u.test(v);

// Validate JSON grammar before constructing any objects. Detect duplicate
// decoded keys (including Unicode-escaped aliases), enforce size/depth/count.
export function decodeFrame(raw){
    if(typeof raw!=='string')invalid();
    if(raw.length>MAX_FRAME||new TextEncoder().encode(raw).length>MAX_FRAME)throw new ProtocolError('TOO_LARGE');
    let i=0,nodes=0;
    const ws=()=>{while(i<raw.length&&/[ \t\r\n]/.test(raw[i]))i++;};
    function str(){
        if(raw[i++]!=='"')invalid();
        const start=i-1;
        while(i<raw.length){
            const c=raw[i++];
            if(c==='"'){try{return JSON.parse(raw.slice(start,i));}catch{invalid();}}
            if(c==='\\'){if(i>=raw.length)invalid();i++;}
            else if(c.charCodeAt(0)<32)invalid();
        }
        invalid();
    }
    function value(depth){
        if(depth>6||++nodes>1024)invalid();
        ws();
        if(raw[i]==='{'){
            i++;ws();const keys=new Set();
            if(raw[i]==='}'){i++;return;}
            while(true){
                ws();const k=str();
                if(FORBIDDEN.has(k)||keys.has(k)||keys.size>=64)invalid();
                keys.add(k);ws();if(raw[i++]!==':')invalid();
                value(depth+1);ws();
                const c=raw[i++];if(c==='}')return;if(c!==',')invalid();
            }
        }
        if(raw[i]==='['){
            i++;ws();if(raw[i]===']'){i++;return;}
            let len=0;
            while(true){if(++len>128)invalid();value(depth+1);ws();const c=raw[i++];if(c===']')return;if(c!==',')invalid();}
        }
        if(raw[i]==='"'){str();return;}
        const m=/^(?:true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(raw.slice(i));
        if(!m)invalid();
        if(!['true','false','null'].includes(m[0])&&!Number.isFinite(Number(m[0])))invalid();
        i+=m[0].length;
    }
    value(0);ws();if(i!==raw.length)invalid();
    try{return JSON.parse(raw);}catch{invalid();}
}
export function validateProgress(v){
    if(v===null)return;
    if(!exact(v,['unit','done','total','ratePerSec','rateSource','etaMs','etaSource'])||
        !['bytes','items','steps'].includes(v.unit)||
        !(v.done===null||safeInt(v.done))||!(v.total===null||safeInt(v.total,1)))invalid();
    for(const [number,source,allowed] of [['ratePerSec','rateSource',['sample','reported']],['etaMs','etaSource',['browser','derived','reported']]]){
        if(v[number]===null){if(v[source]!==null)invalid();}
        else if(typeof v[number]!=='number'||!Number.isFinite(v[number])||v[number]<0||!allowed.includes(v[source]))invalid();
    }
}
// Conservative ASCII HTTP(S) origin only, never a path, credentials, query,
// fragment, local file or arbitrary link. This is display text, not a URI action.
function pageOrigin(value){
    if(typeof value!=='string'||value.length>253)return false;
    const m=/^https?:\/\/([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(?::([0-9]{1,5}))?$/.exec(value);
    if(!m||m[1].split('.').some(part=>!part||part.length>63||part.startsWith('-')||part.endsWith('-')))return false;
    return m[2]===undefined||(Number(m[2])>=1&&Number(m[2])<=65535);
}
export function parseRequest(raw){
    const q=decodeFrame(raw);
    if(!obj(q))invalid();
    if(q.v!==1)throw new ProtocolError('VERSION');
    if(!OPS.has(q.op)||typeof q.requestId!=='string'||!HEX32.test(q.requestId))invalid();
    if(q.op==='hello'){
        if(!exact(q,[...COMMON,'adapterId','profileRef','clientNonce'])||
            !['browser.chrome','browser.chromium','browser.edge','browser.firefox','page.chrome','manager'].includes(q.adapterId)||
            typeof q.profileRef!=='string'||!HEX32.test(q.profileRef)||
            typeof q.clientNonce!=='string'||!HEX64.test(q.clientNonce))invalid();
        return q;
    }
    if(q.op==='register'){
        const keys=[...COMMON,'challengeId','clientProof','requestedScopes'];
        if(Object.hasOwn(q,'features'))keys.push('features');
        if(!exact(q,keys)||
            typeof q.challengeId!=='string'||!HEX32.test(q.challengeId)||
            typeof q.clientProof!=='string'||!HEX64.test(q.clientProof)||
            !Array.isArray(q.requestedScopes)||!q.requestedScopes.length||q.requestedScopes.length>16||
            q.requestedScopes.some(s=>!SCOPES.has(s))||new Set(q.requestedScopes).size!==q.requestedScopes.length)invalid();
        if(Object.hasOwn(q,'features')&&(!Array.isArray(q.features)||q.features.length>2||
            q.features.some(x=>x!=='match-v1'&&x!=='interval-v1')||new Set(q.features).size!==q.features.length))invalid();
        return q;
    }
    if(typeof q.sessionId!=='string'||!HEX32.test(q.sessionId)||!safeInt(q.epoch,1))invalid();
    if(q.op==='close'||q.op==='status'){
        if(!exact(q,[...COMMON,...SESSION]))invalid();
        return q;
    }
    if(q.op==='page-preview'){
        if(!exact(q,[...COMMON,...SESSION,'title','origin','ttlMs'])||!shortText(q.title,120)||!q.title.trim()||!pageOrigin(q.origin)||!safeInt(q.ttlMs,1)||q.ttlMs>15000)invalid();
        return q;
    }
    if(q.op==='page-clear'){
        if(!exact(q,[...COMMON,...SESSION]))invalid();
        return q;
    }
    // No controls or file transfer yet. Reject rather than silently ignore.
    if(q.op==='ack')throw new ProtocolError('UNSUPPORTED');
    const keys=[...COMMON,...SESSION,...TASK];
    if(Object.hasOwn(q,'matchTag'))keys.push('matchTag');
    if(!exact(q,keys)||
        !['browser.chrome','browser.chromium','browser.edge','browser.firefox'].includes(q.adapterId)||
        typeof q.appId!=='string'||!TOKEN.test(q.appId)||
        typeof q.activityId!=='string'||!TOKEN.test(q.activityId)||
        !safeInt(q.generation,1)||!safeInt(q.seq,1)||!safeInt(q.occurredAtMs)||
        q.type!=='download'||!shortText(q.title,120)||
        !safeInt(q.ttlMs,1000)||q.ttlMs>120000||
        !Array.isArray(q.actions)||q.actions.length||q.window!==null||q.resourceRef!==null)invalid();
    const terminal=['completed','failed','cancelled'];
    if(q.op==='end'?!terminal.includes(q.state):!['queued','running','paused','interrupted'].includes(q.state))invalid();
    if(q.error!==null&&(!exact(q.error,['code','retryable'])||!['NETWORK','IO','NO_SPACE','ACCESS','INTERRUPTED','SOURCE','UNKNOWN'].includes(q.error.code)||typeof q.error.retryable!=='boolean'))invalid();
    if(q.state==='failed'&&q.error===null)invalid();
    if(Object.hasOwn(q,'matchTag')&&q.matchTag!==null&&(typeof q.matchTag!=='string'||!HEX64.test(q.matchTag)))invalid();
    validateProgress(q.progress);
    if(q.progress!==null&&q.progress.unit!=='bytes')invalid();
    return q;
}
export function proofInput(role,{clientOwner,serverOwner,adapterId,profileRef,grantGeneration,challengeId,clientNonce,serverNonce}){
    if(!['server','client'].includes(role)||![clientOwner,serverOwner].every(v=>typeof v==='string'&&OWNER.test(v))||
        ![adapterId,profileRef].every(v=>typeof v==='string'&&TOKEN.test(v))||
        ![grantGeneration,challengeId].every(v=>typeof v==='string'&&HEX32.test(v))||
        ![clientNonce,serverNonce].every(v=>typeof v==='string'&&HEX64.test(v)))invalid();
    return ['LB1',role,clientOwner,serverOwner,adapterId,profileRef,grantGeneration,challengeId,clientNonce,serverNonce].join('|');
}
export function fixedProofEqual(a,b){
    if(typeof a!=='string'||typeof b!=='string'||!HEX64.test(a)||!HEX64.test(b))return false;
    let diff=0;for(let i=0;i<64;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);
    return diff===0;
}
