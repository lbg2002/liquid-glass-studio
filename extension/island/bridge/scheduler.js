// Bounded single-source coalescer. Monotonic clock and one-shot timer injected.
const CAP={auto:0,balanced:1000,battery:2000,eco:5000};
export function resolveBridgeInterval({power={},mode='touch-only',user='auto',app='auto',suspended=false,lowBattery=25}={}) {
    if(suspended)return null;
    let interval=1000;
    if(['paused','eco-css'].includes(mode)||power.powerProfile==='power-saver'&&power.powerProfileKnown||
        power.onBatteryKnown&&power.onBattery&&power.batteryPercent>=0&&power.batteryPercent<=lowBattery)interval=5000;
    else if(!power.onBatteryKnown||!power.powerProfileKnown||power.onBattery)interval=2000;
    else if(power.powerProfile==='performance')interval=500;
    return Math.max(interval,CAP[user]??2000,CAP[app]??2000);
}
export class BridgeScheduler {
    constructor({clock,schedule,cancel,flush,flushItem=null,interval=2000,maxPending=64,initialDelay=false}){
        this.clock=clock;this.schedule=schedule;this.cancel=cancel;this.flush=flush;
        this.interval=interval;this.maxPending=maxPending;this.flushItem=flushItem;this.initialDelay=initialDelay;
        this.pending=new Map();this.ready=new Map();this.handle=null;this.last=-Infinity;this.closed=false;
    }
    put(key,value){
        if(this.closed||this.interval===null)return false;
        if(!this.pending.has(key)&&!this.ready.has(key)&&this.pending.size+this.ready.size>=this.maxPending)return false;
        // A key not yet flushed in this window may receive its latest value.
        if(this.ready.has(key))this.ready.set(key,value);else this.pending.set(key,value);
        this._arm();return true;
    }
    urgent(key,value){
        if(this.closed||this.interval===null)return false;
        this.pending.delete(key);this.ready.delete(key);
        if(!this.pending.size&&!this.ready.size)this._clear();
        if(this.flushItem)this.flushItem(key,value);else this.flush([[key,value]]);return true;
    }
    drop(key){this.pending.delete(key);this.ready.delete(key);if(!this.pending.size&&!this.ready.size)this._clear();}
    setInterval(interval){
        if(this.interval===interval)return;
        this.interval=interval;this._clear();
        if(interval===null){this.pending.clear();this.ready.clear();}
        else {
            // A stricter policy cannot let the rest of a previous window bypass it.
            for(const [key,value] of this.ready)if(!this.pending.has(key))this.pending.set(key,value);
            this.ready.clear();this._arm();
        }
    }
    _clear(){if(this.handle!==null){this.cancel(this.handle);this.handle=null;}}
    _arm(){
        if(this.closed||this.interval===null||(!this.pending.size&&!this.ready.size)||this.handle!==null)return;
        const delay=this.ready.size?0:this.initialDelay&&this.last===-Infinity?this.interval:Math.max(0,this.last+this.interval-this.clock());
        this.handle=this.schedule(Math.max(1,Math.ceil(delay)),()=>{
            this.handle=null;
            if(this.closed||this.interval===null)return;
            if(!this.ready.size){
                if(!this.pending.size)return;
                this.ready=this.pending;this.pending=new Map();this.last=this.clock();
            }
            const start=this.clock(),batch=[];
            // Item mode measures actual processing time, not array extraction.
            // A single item is not preemptible; yield before the next item.
            try{
                for(const [k,v] of this.ready){
                    this.ready.delete(k);
                    batch.push([k,v]);
                    if(this.flushItem)this.flushItem(k,v);
                    if(batch.length>=16||this.clock()-start>=2)break;
                }
                if(!this.flushItem)this.flush(batch);
            }finally{this._arm();}
        });
    }
    destroy(){this.closed=true;this._clear();this.pending.clear();this.ready.clear();}
}
