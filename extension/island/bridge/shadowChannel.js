import GLib from 'gi://GLib';
import {GrantSource} from './grantSource.js';
import {EntropyPool} from './entropy.js';
import {BridgeSessions} from './sessions.js';
import {bridgeProof} from './proof.js';
import {BridgeScheduler} from './scheduler.js';
import {BridgeStore} from './store.js';

const clock=()=>GLib.get_monotonic_time()/1000;
const schedule=(ms,cb)=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{cb();return GLib.SOURCE_REMOVE;});
const cancel=id=>GLib.Source.remove(id);

// Authenticated shadow channel only. No legacy activity, toast, actions,
// filename/path or production UI. Existing downloads provider is untouched.
export class ShadowChannel {
    constructor({helper,root,owner,emit}){
        this.closed=false;this.selected=[];this.interval=null;this.keys=new Set();
        this.store=new BridgeStore(clock);
        this.scheduler=new BridgeScheduler({clock,schedule,cancel,interval:null,
            flush:batch=>{for(const [key,record] of batch)if(this.keys.has(key))this.store.put(key,record);}});
        const changed=()=>{
            if(this.closed)return;
            if(this.grants?.status().count>0)void this.entropy.fill();
            this.sessions?.revalidate();
        };
        this.entropy=new EntropyPool(()=>this.sessions?.revalidate());
        this.grants=new GrantSource({helper,root,onChanged:changed});
        this.sessions=new BridgeSessions({clock,wallClock:()=>Math.floor(Date.now()/1000),
            randomHex:n=>this.entropy.take(n),proof:bridgeProof,
            digest:s=>GLib.compute_checksum_for_data(GLib.ChecksumType.SHA256,new TextEncoder().encode(s)),
            grant:(a,p)=>this.grants.get(a,p),owner,schedule,cancel,emit,
            enabled:()=>!this.closed&&!!owner()&&this.interval!==null&&this.entropy.ready&&this.grants.status().state==='ready'&&this.grants.status().count>0,
            interval:()=>this.interval??2000,
            accept:(sid,ref,record,terminal)=>this._accept(sid,ref,record,terminal),
            invalidate:(sid,ref)=>this._invalidate(sid,ref)});
    }
    _accept(sid,ref,record,terminal){
        if(this.closed||this.interval===null)return false;
        const key=sid+':'+ref;
        if(terminal){
            this.scheduler.drop(key);this.keys.delete(key);
            this.store.invalidate(k=>k===key);return true;
        }
        if(!this.keys.has(key)&&this.keys.size>=64)return false;
        if(!this.scheduler.put(key,record))return false;
        this.keys.add(key);return true;
    }
    _invalidate(sid,ref){
        const match=k=>ref?k===sid+':'+ref:k.startsWith(sid+':');
        for(const k of this.keys)if(match(k)){this.scheduler.drop(k);this.keys.delete(k);}
        this.store.invalidate(match);
    }
    configure(ids,interval){
        if(this.closed)return;
        this.interval=interval;this.selected=interval===null?[]:[...ids];
        this.scheduler.setInterval(interval);
        this.grants.configure(this.selected);
        this.sessions.revalidate();
        if(!this.selected.length){this.keys.clear();this.store.clear();}
    }
    request(sender,raw){return this.sessions.request(sender,raw);}
    status(){return this.sessions.status();}
    ownerGone(sender){this.sessions.ownerGone(sender);}
    revalidate(){this.sessions.revalidate();}
    destroy(){
        if(this.closed)return;this.closed=true;
        this.sessions.destroy();this.grants.destroy();this.entropy.destroy();this.scheduler.destroy();this.keys.clear();this.store.clear();
    }
}
