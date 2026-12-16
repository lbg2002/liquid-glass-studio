// Bounded event-driven directory work. No idle polling; one wake source.
// An invalidated job retains its concurrency slot until its promise settles.
export class FileWorkQueue {
    constructor({clock,schedule,cancel,run,removed=()=>{},maxEntries=64,maxJobs=8}){
        Object.assign(this,{clock,schedule,cancel,run,removed,maxEntries,maxJobs});
        this.entries=new Map();this.jobs=new Set();this.timer=null;this.deadline=null;this.closed=false;
    }
    add(path,entry){
        if(this.closed||this.entries.has(path)||this.entries.size>=this.maxEntries)return false;
        Object.assign(entry,{due:null,expires:Infinity,job:null});this.entries.set(path,entry);return true;
    }
    touch(path,delay,ttl){
        const e=this.entries.get(path);if(!e||this.closed)return false;
        e.expires=this.clock()+ttl;
        if(delay!==null&&e.due===null)e.due=this.clock()+delay;
        this._arm();return true;
    }
    current(path,e,job){return !this.closed&&this.entries.get(path)===e&&e.job===job&&!job.cancelled;}
    _abort(e){
        if(e.job){const job=e.job;e.job=null;job.cancelled=true;try{job.abort?.();}catch{}}
    }
    remove(path){
        const e=this.entries.get(path);if(!e)return;
        this.entries.delete(path);this._abort(e);this.removed(e);this._arm();
    }
    move(from,to){
        const e=this.entries.get(from);if(!e||from===to)return null;
        this.remove(to);this.entries.delete(from);this._abort(e);e.due=null;
        this.entries.set(to,e);this._arm();return e;
    }
    clear(){
        for(const path of [...this.entries.keys()])this.remove(path);
        this._arm();
    }
    _arm(){
        let deadline=Infinity;
        if(!this.closed)for(const e of this.entries.values()){
            deadline=Math.min(deadline,e.expires);
            if(!e.job&&e.due!==null&&this.jobs.size<this.maxJobs)deadline=Math.min(deadline,e.due);
        }
        if(this.deadline===deadline)return;
        if(this.timer!==null)this.cancel(this.timer);
        this.timer=null;this.deadline=deadline;
        if(Number.isFinite(deadline))this.timer=this.schedule(Math.max(1,Math.ceil(deadline-this.clock())),()=>{
            this.timer=null;this.deadline=null;this._drain();
        });
    }
    _drain(){
        if(this.closed)return;
        const now=this.clock();
        for(const [path,e] of this.entries)if(e.expires<=now)this.remove(path);
        for(const [path,e] of this.entries){
            if(this.jobs.size>=this.maxJobs)break;
            if(e.job||e.due===null||e.due>now)continue;
            e.due=null;const job={cancelled:false,abort:null};e.job=job;this.jobs.add(job);
            Promise.resolve().then(()=>{
                if(this.current(path,e,job))return this.run(path,e,job);
            }).catch(()=>{}).finally(()=>{
                this.jobs.delete(job);if(e.job===job)e.job=null;this._arm();
            });
        }
        this._arm();
    }
    destroy(){if(this.closed)return;this.closed=true;this.clear();}
}
