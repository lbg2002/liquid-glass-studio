// Internal normalized snapshots only; never expose raw input or authority.
const TERMINAL=new Set(['completed','failed','cancelled']);
const STATES=new Set(['queued','running','paused','interrupted',...TERMINAL]);
export class BridgeStore {
    constructor(clock){this.clock=clock;this.active=new Map();this.tombstones=new Map();}
    _prune(){
        const now=this.clock();
        for(const [key,t] of this.tombstones)if(t.until<=now)this.tombstones.delete(key);
    }
    put(key,record){
        this._prune();
        if(typeof key!=='string'||!STATES.has(record?.state)||!Number.isSafeInteger(record.seq)||record.seq<=0)return false;
        const old=this.active.get(key);
        if(this.tombstones.has(key)||old&&record.seq<=old.seq)return false;
        if(TERMINAL.has(record.state)){
            if(!old&&this.active.size>=64)return false;
            this.active.delete(key);
            if(this.tombstones.size>=128)this.tombstones.delete(this.tombstones.keys().next().value);
            this.tombstones.set(key,{until:this.clock()+120000,seq:record.seq});
            return true;
        }
        if(!old&&this.active.size>=64)return false;
        this.active.set(key,{...record,receivedAt:this.clock()});return true;
    }
    invalidate(predicate){for(const [k,v] of this.active)if(predicate(k,v))this.active.delete(k);}
    clear(){this.active.clear();this.tombstones.clear();}
}
