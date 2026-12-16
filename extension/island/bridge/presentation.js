// Only the local controller may read these projections; no public D-Bus list.
import {projectBridgeDownload} from './projection.js';
import {arbitrate} from './localArbitration.js';
const MAX_TERMINAL=128, DISPLAY_MS=12000;
export class DownloadPresentation {
    constructor({clock,schedule,cancel,changed=()=>{}}){
        Object.assign(this,{clock,schedule,cancel,changed});
        this.visible=new Set();this.active=new Map();this.terminal=new Map();
        this.timer=null;this.deadline=null;this.closed=false;
    }
    _notify(){if(!this.closed)this.changed();}
    configure(ids){
        const next=new Set(ids);
        if(next.size===this.visible.size&&[...next].every(id=>this.visible.has(id)))return;
        this.visible=next;
        for(const [key,r] of this.terminal)if(!next.has(r.record.adapterId))this.terminal.delete(key);
        this._arm();this._notify();
    }
    update(key,record){
        if(this.closed)return;
        this.active.set(key,{...record,observedAt:this.clock()});
        if(this.visible.has(record.adapterId))this._notify();
    }
    end(key,record){
        if(this.closed)return;
        this.active.delete(key);
        // No timer or terminal cache for an invisible adapter.
        if(!this.visible.has(record.adapterId))return;
        if(this.terminal.size>=MAX_TERMINAL)this.terminal.delete(this.terminal.keys().next().value);
        this.terminal.set(key,{record:{...record,observedAt:this.clock()},until:this.clock()+DISPLAY_MS});
        this._arm();this._notify();
    }
    invalidate(match,keepTerminal=false){
        let changed=false;
        for(const [key,r] of this.active)if(match(key)){this.active.delete(key);changed||=this.visible.has(r.adapterId);}
        if(!keepTerminal)for(const [key,r] of this.terminal)if(match(key)){this.terminal.delete(key);changed||=this.visible.has(r.record.adapterId);}
        this._arm();if(changed)this._notify();
    }
    clearTerminal(){if(this.terminal.size){this.terminal.clear();this._arm();this._notify();}}
    _arm(){
        let next=Infinity;
        for(const t of this.terminal.values())next=Math.min(next,t.until);
        if(next===this.deadline)return;
        if(this.timer!==null)this.cancel(this.timer);
        this.timer=null;this.deadline=next;
        if(!this.closed&&Number.isFinite(next))this.timer=this.schedule(Math.max(1,Math.ceil(next-this.clock())),()=>{
            this.timer=null;this.deadline=null;
            const now=this.clock();
            for(const [key,r] of this.terminal)if(r.until<=now)this.terminal.delete(key);
            this._arm();this._notify();
        });
    }
    reconcile(files=[],{locked=false,sharing=false}={}){
        const out=[],hidden=new Set();
        if(this.closed||locked||sharing)return {cards:out,hidden};
        const now=this.clock(),entries=[];
        const add=(key,record)=>{
            if(this.visible.has(record.adapterId))entries.push({key,record,at:record.observedAt});
        };
        for(const [k,r] of this.active)add(k,r);
        for(const [k,t] of this.terminal)if(t.until>now)add(k,t.record);
        const pairs=arbitrate(entries,files);
        for(const e of entries){
            const card=projectBridgeDownload(e.record,{visible:true});
            if(!card)continue;
            const fileId=pairs.get(e.key);
            if(fileId){hidden.add(fileId);card.id=fileId;}
            out.push(card);
        }
        return {cards:out,hidden};
    }
    cards(options){return this.reconcile([],options).cards;}
    destroy(){
        if(this.closed)return;
        this.closed=true;this.visible.clear();this.active.clear();this.terminal.clear();
        if(this.timer!==null)this.cancel(this.timer);
        this.timer=null;this.deadline=null;
    }
}
