import GLib from 'gi://GLib';
import {GrantSource} from './grantSource.js';
import {EntropyPool} from './entropy.js';
import {BridgeSessions} from './sessions.js';
import {bridgeProof} from './proof.js';
import {BridgeScheduler} from './scheduler.js';
import {BridgeStore} from './store.js';
import {DownloadPresentation} from './presentation.js';
import {deriveMatchKey} from './matchTag.js';

const clock=()=>GLib.get_monotonic_time()/1000;
const schedule=(ms,cb)=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{cb();return GLib.SOURCE_REMOVE;});
const cancel=id=>GLib.Source.remove(id);

// Authenticated channel with optional local-only projection. No legacy
// D-Bus activity, toast, actions or filename/path. Existing provider is untouched.
export class ShadowChannel {
    constructor({helper,root,owner,emit,onChanged=()=>{}}){
        this.closed=false;this.selected=[];this.interval=null;this.keys=new Set();this.owner=owner;
        this.store=new BridgeStore(clock);this.pages=new Map();this.pageVisible=false;this.sharing=false;this.onChanged=onChanged;
        this.presentation=new DownloadPresentation({clock,schedule,cancel,changed:onChanged});
        this.scheduler=new BridgeScheduler({clock,schedule,cancel,interval:null,
            flushItem:(key,record)=>{if(this.keys.has(key)&&this.store.put(key,record))this.presentation.update(key,record);}});
        const changed=()=>{
            if(this.closed)return;
            this.presentation.clearTerminal();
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
            interval:()=>this.interval??2000,onSessionsChanged:()=>this.onChanged(),
            allowMatch:id=>this.presentation.visible.has(id),deriveMatch:deriveMatchKey,
            allowPage:id=>id==='page.chrome'&&this.pageVisible&&!this.sharing,
            acceptPage:(sid,ref,record)=>{if(!this.pageVisible||this.sharing||this.closed||this.pages.size>=8)return false;
                this.pages.set(sid+':'+ref,{...record,until:clock()+record.ttlMs});this.onChanged();return true;},
            accept:(sid,ref,record,terminal)=>this._accept(sid,ref,record,terminal),
            invalidate:(sid,ref,reason)=>this._invalidate(sid,ref,reason)});
    }
    _accept(sid,ref,record,terminal){
        if(this.closed||this.interval===null)return false;
        const key=sid+':'+ref;
        if(terminal){
            this.scheduler.drop(key);this.keys.delete(key);
            this.store.invalidate(k=>k===key);this.presentation.end(key,record);return true;
        }
        if(!this.keys.has(key)&&this.keys.size>=64)return false;
        if(!this.scheduler.put(key,record))return false;
        this.keys.add(key);return true;
    }
    _invalidate(sid,ref,reason){
        const match=k=>ref?k===sid+':'+ref:k.startsWith(sid+':');
        for(const k of this.keys)if(match(k)){this.scheduler.drop(k);this.keys.delete(k);}
        this.store.invalidate(match);
        let pageChanged=false;for(const k of this.pages.keys())if(match(k)){this.pages.delete(k);pageChanged=true;}
        if(pageChanged)this.onChanged();
        this.presentation.invalidate(match,reason==='CLOSED'||reason==='IDLE');
    }
    setSharing(active){
        if(this.closed||this.sharing===Boolean(active))return;
        this.sharing=Boolean(active);
        if(this.sharing){
            // Forget title/origin now, not only at the next render. Revoking the
            // short-lived page session does not disconnect download adapters.
            this.pages.clear();
            this.sessions.revalidate();
            this.presentation.reconcile([],{sharing:true});
        }
        this.onChanged();
    }
    configure(ids,interval,visible=[]){
        if(this.closed)return;
        this.interval=interval;this.selected=interval===null?[]:[...ids];
        this.pageVisible=this.selected.includes('page.chrome')&&visible.includes('page.chrome');
        if(!this.pageVisible&&this.pages.size){this.pages.clear();this.onChanged();}
        this.scheduler.setInterval(interval);
        this.presentation.configure(interval===null?[]:visible.filter(id=>this.selected.includes(id)));
        this.grants.configure(this.selected);
        this.sessions.revalidate();
        if(!this.selected.length){this.keys.clear();this.store.clear();}
    }
    _pageCards({locked=false,sharing=false}={}){
        if(!this.pageVisible||locked||sharing||!this.owner())return [];
        return [...this.pages.values()].filter(r=>r.until>clock()).map(r=>({
            id:r.viewId,kind:'alert',sourceLabel:'Chrome · 网页分享',title:r.title,subtitle:r.origin,
            iconName:'web-browser-symbolic',priority:35,actions:[],canControl:false,canDismiss:false,
        }));
    }
    cards(options){return this.reconcile([],options).cards;}
    reconcile(files,options){if(this.sharing||!this.owner())return {cards:[],hidden:new Set()};
        const result=this.presentation.reconcile(files,options);result.cards.push(...this._pageCards(options));return result;}
    request(sender,raw){return this.sessions.request(sender,raw);}
    matchingSessions(){return this.closed?[]:this.sessions.matchingSessions();}
    status(){return this.sessions.status();}
    ownerGone(sender){this.sessions.ownerGone(sender);}
    revalidate(){if(!this.owner())this.presentation.clearTerminal();this.sessions.revalidate();}
    destroy(){
        if(this.closed)return;this.closed=true;
        this.sessions.destroy();this.grants.destroy();this.entropy.destroy();this.scheduler.destroy();this.presentation.destroy();this.pages.clear();this.keys.clear();this.store.clear();
    }
}
