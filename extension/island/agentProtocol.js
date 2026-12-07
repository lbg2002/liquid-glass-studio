// Managed local-agent protocol. Tokens prevent accidental cross-agent writes,
// not malicious programs running with the same Unix user identity.
import {validateComponents,validateInteraction,actionSpec,isInteractive,interactionEvent} from './agentCards.js';
const fields=new Set(['kind','title','subtitle','body','sourceLabel','iconName','accentHex','progress','ttlMs','silent','components','interaction']);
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
    if(p.components!==undefined)p.components=validateComponents(p.components);
    if(p.interaction!==undefined)p.interaction=validateInteraction(p.interaction);
    if(p.components&&p.interaction)throw Error('Use either components or an interaction');
    if(isInteractive(p)&&((p.body||'').length>240||(p.subtitle||'').length>120||p.title.length>80))
        throw Error('Interactive prompt too long (title 80, body 240, subtitle 120)');
    if(p.interaction?.type==='approve'&&!p.body?.trim())throw Error('Approval request needs explicit operation details');
    p.ttlMs=p.ttlMs??60000;
    if(!Number.isInteger(p.ttlMs)||p.ttlMs<1000||p.ttlMs>600000)throw Error('TTL must be 1–600 seconds');
    return p;
}
export class AgentActivityRegistry {
    constructor({put,remove,clock=()=>Date.now(),limit=32}){
        this.entries=new Map();this.results=new Map();this.serial=0;this.put=put;this.remove=remove;this.clock=clock;this.limit=limit;
    }
    _prune(){
        const now=this.clock();
        for(const [id,r] of this.results)if(r.until<=now)this.results.delete(id);
        while(this.results.size>128)this.results.delete(this.results.keys().next().value);
    }
    nextResultExpiry(){
        this._prune();
        let earliest=null;
        for(const r of this.results.values())earliest=earliest===null?r.until:Math.min(earliest,r.until);
        return earliest;
    }
    _settle(fullId,rec,event){
        this.entries.delete(fullId);
        this.results.set(fullId,{token:rec.token,event:{...event,id:fullId.slice(6),atMs:this.clock()},until:this.clock()+120000});
        this._prune();
    }
    forget(fullId,reason='expired'){
        const rec=this.entries.get(fullId);
        if(rec)this._settle(fullId,rec,{status:reason==='expired'?'timed_out':reason==='user'?'dismissed':reason==='cleared'?'cancelled':'unavailable',type:'terminal',reason});
    }
    clear(){this.entries.clear();this.results.clear();}
    complete(fullId,type,value,generation){
        const rec=this.entries.get(fullId);
        if(!rec||rec.generation!==generation||rec.expiresAtMs<=this.clock())return false;
        const event=interactionEvent(rec.payload,type,value);
        if(!event)return false;
        this._settle(fullId,rec,event);
        this.remove(fullId);
        return true;
    }
    run(request){
        if(!request||typeof request!=='object'||Array.isArray(request))return agentError('INVALID','Expected an object');
        const {op,id,token,payload}=request;
        if(op==='list'){
            return {ok:true,activities:[...this.entries].map(([id,r])=>({id:id.slice(6),...r.payload,expiresAtMs:r.expiresAtMs}))};
        }
        if(!validAgentId(id)||!validAgentToken(token))return agentError('INVALID','Invalid activity ID or token');
        this._prune();
        const fullId='agent:'+id,rec=this.entries.get(fullId),result=this.results.get(fullId);
        if(op==='result'){
            if(!rec&&!result)return agentError('NOT_FOUND','No activity or retained result');
            if((rec||result).token!==token)return agentError('FORBIDDEN','Activity token mismatch');
            return result?{ok:true,...result.event}:{ok:true,id,status:'pending',expiresAtMs:rec.expiresAtMs};
        }
        if(op==='create'){
            if(rec||result)return agentError('EXISTS','Activity ID is active or recently completed; use a new ID');
            if(this.entries.size>=this.limit)return agentError('LIMIT','Too many managed activities');
        }else{
            if(!rec)return agentError('NOT_FOUND','Activity expired or was dismissed');
            if(rec.token!==token)return agentError('FORBIDDEN','Activity token mismatch');
        }
        if(op==='clear'){
            if(!this.remove(fullId))return agentError('NOT_FOUND','Activity is gone');
            this.forget(fullId,'cleared');return {ok:true,id};
        }
        if(!['create','update','finish'].includes(op))return agentError('INVALID','Unknown operation');
        if(rec&&isInteractive(rec.payload))return agentError('IMMUTABLE','An interactive request cannot be edited; cancel it and create a new ID');
        if(rec&&(payload?.interaction!==undefined||payload?.components?.some?.(x=>x?.type==='button')))
            return agentError('IMMUTABLE','Create a new activity for interactive content');
        const now=this.clock();
        if(rec&&op==='update'&&now-rec.updatedAtMs<250)return agentError('RATE_LIMIT','Wait at least 250ms between updates');
        let p;
        try{p=validateAgentPayload(payload||{},rec?.payload||null);}
        catch(error){return agentError('INVALID',error.message);}
        if(op==='finish'){
            p={...p,kind:'status',progress:1,ttlMs:payload?.ttlMs??12000,silent:payload?.silent??false};
        }else if(op==='update')p={...p,silent:true};
        const generation=rec?.generation??++this.serial;
        const rendered={...p,sourceLabel:'Agent · '+(p.sourceLabel||id.split(':')[0]),priority:p.interaction?80:50,
            agentProfile:id.split(':')[0],
            agentQuietRenewal:op==='update',
            actions:actionSpec(p),replyPlaceholder:p.interaction?.type==='input'?p.interaction.placeholder:'',
            agentGeneration:generation};
        if(p.interaction?.type==='approve')rendered.title='操作确认 · '+p.title;
        if(!this.put(fullId,rendered))return agentError('REJECTED','Activity could not be displayed');
        this.entries.set(fullId,{token,payload:p,generation,updatedAtMs:now,expiresAtMs:now+p.ttlMs});
        return {ok:true,id,expiresAtMs:now+p.ttlMs};
    }
}
