// Managed local-agent protocol. Tokens prevent accidental cross-agent writes,
// not malicious programs running with the same Unix user identity.
const fields=new Set(['kind','title','subtitle','body','sourceLabel','iconName','accentHex','progress','ttlMs','silent']);
const idPattern=/^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}$/;
export function agentError(code,message){return {ok:false,error:{code,message}};}
export function validAgentId(id){return typeof id==='string'&&idPattern.test(id)&&!id.startsWith('agent:');}
export function validAgentToken(token){return typeof token==='string'&&/^[a-f0-9]{64}$/.test(token);}
export function validateAgentPayload(input,previous=null){
    if(!input||typeof input!=='object'||Array.isArray(input)||Object.keys(input).some(k=>!fields.has(k)))
        throw Error('Unsupported activity fields');
    const p={...(previous||{}),...input};
    if(!['status','progress','alert'].includes(p.kind||'status'))throw Error('Invalid kind');
    p.kind=p.kind||'status';
    for(const [key,max] of Object.entries({title:160,subtitle:240,body:2000,sourceLabel:64,iconName:100})){
        if(p[key]!==undefined&&(typeof p[key]!=='string'||p[key].length>max||/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(p[key])))
            throw Error('Invalid '+key);
    }
    if(!p.title?.trim())throw Error('Title is required');
    if(p.accentHex!==undefined&&(typeof p.accentHex!=='string'||!/^#[a-fA-F0-9]{6}$/.test(p.accentHex)))throw Error('Invalid accentHex');
    if(p.iconName&&!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(p.iconName))throw Error('Invalid iconName');
    if(p.progress!==undefined&&(!Number.isFinite(p.progress)||p.progress<0||p.progress>1))throw Error('Invalid progress');
    if(p.silent!==undefined&&typeof p.silent!=='boolean')throw Error('Invalid silent');
    p.ttlMs=p.ttlMs??60000;
    if(!Number.isInteger(p.ttlMs)||p.ttlMs<1000||p.ttlMs>600000)throw Error('TTL must be 1–600 seconds');
    return p;
}
export class AgentActivityRegistry {
    constructor({put,remove,clock=()=>Date.now(),limit=32}){
        this.entries=new Map();this.put=put;this.remove=remove;this.clock=clock;this.limit=limit;
    }
    forget(fullId){this.entries.delete(fullId);}
    clear(){this.entries.clear();}
    run(request){
        if(!request||typeof request!=='object'||Array.isArray(request))return agentError('INVALID','Expected an object');
        const {op,id,token,payload}=request;
        if(op==='list'){
            return {ok:true,activities:[...this.entries].map(([id,r])=>({id:id.slice(6),...r.payload,expiresAtMs:r.expiresAtMs}))};
        }
        if(!validAgentId(id)||!validAgentToken(token))return agentError('INVALID','Invalid activity ID or token');
        const fullId='agent:'+id,rec=this.entries.get(fullId);
        if(op==='create'){
            if(rec)return agentError('EXISTS','Activity already exists');
            if(this.entries.size>=this.limit)return agentError('LIMIT','Too many managed activities');
        }else{
            if(!rec)return agentError('NOT_FOUND','Activity expired or was dismissed');
            if(rec.token!==token)return agentError('FORBIDDEN','Activity token mismatch');
        }
        if(op==='clear'){
            if(!this.remove(fullId))return agentError('NOT_FOUND','Activity is gone');
            this.forget(fullId);return {ok:true,id};
        }
        if(!['create','update','finish'].includes(op))return agentError('INVALID','Unknown operation');
        const now=this.clock();
        if(rec&&op==='update'&&now-rec.updatedAtMs<250)return agentError('RATE_LIMIT','Wait at least 250ms between updates');
        let p;
        try{p=validateAgentPayload(payload||{},rec?.payload||null);}
        catch(error){return agentError('INVALID',error.message);}
        if(op==='finish'){
            p={...p,kind:'status',progress:1,ttlMs:payload?.ttlMs??12000,silent:payload?.silent??false};
        }else if(op==='update')p={...p,silent:true};
        const rendered={...p,sourceLabel:'Agent · '+(p.sourceLabel||id.split(':')[0]),priority:50};
        if(!this.put(fullId,rendered))return agentError('REJECTED','Activity could not be displayed');
        this.entries.set(fullId,{token,payload:p,updatedAtMs:now,expiresAtMs:now+p.ttlMs});
        return {ok:true,id,expiresAtMs:now+p.ttlMs};
    }
}
