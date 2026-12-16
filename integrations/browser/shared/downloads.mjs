// Read-only browser download normalization. Never retain a raw DownloadItem.
const SAFE_DANGER=new Set(['safe','accepted','allowlisted','deepScannedSafe']);
const TERMINAL=new Set(['completed','failed','cancelled']);
const uint=v=>Number.isSafeInteger(v)&&v>=0;
const finite=v=>Number.isFinite(v)&&v>=0&&v<=Number.MAX_SAFE_INTEGER;
const CANCELLED=new Set(['USER_CANCELED']);
function errorOf(error,retryable){
    const e=typeof error==='string'?error:'';
    const code=e.startsWith('NETWORK_')?'NETWORK':e==='FILE_NO_SPACE'?'NO_SPACE':
        e==='FILE_ACCESS_DENIED'?'ACCESS':e.startsWith('FILE_')?'IO':
        e.startsWith('SERVER_')?'SOURCE':e.startsWith('USER_')?'INTERRUPTED':'UNKNOWN';
    return {code,retryable};
}
function startMillis(value){
    if(typeof value!=='string'||value.length>40||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,3})?(?:Z|[+-]\d\d:\d\d)$/.test(value))return null;
    const ms=Date.parse(value);
    return uint(ms)?ms:null;
}
export function normalizeDownload(item,previous=null,{now=0,wall=Date.now(),interval=2000}={}){
    // Require an explicit non-private flag; missing identity is not guessed.
    if(!item||item.incognito!==false||!uint(item.id))return null;
    const start=startMillis(item.startTime);
    if(start===null)return null;
    const activityId='d.'+item.id+'.'+start;
    if(previous?.activityId!==activityId)previous=null;
    if(!['in_progress','complete','interrupted'].includes(item.state))return null;
    let state,error=null;
    if(!SAFE_DANGER.has(item.danger)){
        state='interrupted';error={code:'SOURCE',retryable:true};
    }else if(item.state==='complete')state='completed';
    else if(item.state==='interrupted'){
        if(CANCELLED.has(item.error))state='cancelled';
        else {state=item.canResume===true?'interrupted':'failed';error=errorOf(item.error,item.canResume===true);}
    }else state=item.paused===true?'paused':'running';
    const done=uint(item.bytesReceived)?item.bytesReceived:null;
    // fileSize is not transfer total (compression and preallocation differ).
    const total=done!==null&&uint(item.totalBytes)&&item.totalBytes>0&&done<=item.totalBytes?item.totalBytes:null;
    let rate=null,eta=null,etaSource=null,zeros=0;
    if(state==='running'){
        const elapsed=now-(previous?.at??now);
        const same=previous?.state==='running'&&previous.total===total&&done!==null&&previous.done!==null&&
            done>=previous.done&&elapsed>=250&&elapsed<=Math.max(10000,2*interval);
        if(same){
            const delta=done-previous.done;
            zeros=delta===0?(previous.zeros??0)+1:0;
            const instant=delta*1000/elapsed;
            if(delta>0&&finite(instant))rate=previous.rate!==null&&finite(previous.rate)?0.3*instant+0.7*previous.rate:instant;
            else if(zeros<2&&finite(previous.rate))rate=previous.rate;
        }
        const expected=startMillis(item.estimatedEndTime);
        // A stale/zero-growth estimate must not keep counting down forever.
        if(zeros<2&&expected!==null&&expected>wall&&finite(expected-wall)){
            eta=expected-wall;etaSource='browser';
        }else if(zeros<2&&rate>0&&total!==null&&total>done){
            const value=(total-done)*1000/rate;
            if(finite(value)){eta=value;etaSource='derived';}
        }
    }
    const data={activityId,state,progress:{unit:'bytes',done,total,ratePerSec:rate,
        rateSource:rate===null?null:'sample',etaMs:eta,etaSource},error};
    const sample={activityId,state,done,total,rate,zeros,at:now};
    return {data,sample,terminal:TERMINAL.has(state)};
}

/** One-shot, active-only sampler. No browser/desktop startup or permission
 * changes here. The trusted worker owns authorization, port and lifecycle.
 */
export class DownloadCollector {
    constructor({query,publish,schedule,cancel,clock,wallClock=()=>Date.now(),interval=2000,maxActive=32,onIdle=()=>{},onError=()=>{}}){
        Object.assign(this,{query,publish,schedule,cancel,clock,wallClock,onIdle,onError});
        this.interval=Math.min(5000,Math.max(500,interval));
        this.limit=Math.min(32,Math.max(1,maxActive));
        this.records=new Map();this.hints=new Map();this.retired=new Map();
        this.timer=null;this.due=null;this.busy=false;this.inFlight=new Set();
        this.lastPoll=-Infinity;this.lastRunWasHint=false;this.enabled=false;this.epoch=0;this.idleNotified=true;
    }
    start(){if(!this.enabled){this.enabled=true;this.epoch++;this.lastPoll=-Infinity;}}
    setInterval(ms){
        if(!Number.isFinite(ms))return;
        const next=Math.min(5000,Math.max(500,Math.ceil(ms)));
        if(next===this.interval)return;
        this.interval=next;
        this._clear();this._arm();
    }
    hint(id,reason='changed'){
        if(!this.enabled||!uint(id)||!['created','changed','recover'].includes(reason))return false;
        if(!this.hints.has(id)&&this.hints.size>=this.limit)return false;
        if(reason==='created')this.inFlight.delete(id);
        const prior=this.hints.get(id);
        this.hints.set(id,prior==='created'?'created':reason);
        this.idleNotified=false;this._arm();return true;
    }
    forget(id){
        this.hints.delete(id);this.records.delete(id);this.inFlight.delete(id);
        this._arm();
    }
    _clear(){if(this.timer!==null)this.cancel(this.timer);this.timer=null;this.due=null;}
    _running(){return [...this.records].filter(([,r])=>r.sample.state==='running').map(([id])=>id);}
    _arm(){
        if(!this.enabled||this.busy)return;
        const now=this.clock(),running=this._running();
        const due=this.hints.size?now+1:running.length?Math.max(now+1,this.lastPoll+this.interval):null;
        if(due===null){
            this._clear();
            this.lastPoll=-Infinity;this.lastRunWasHint=false;
            if(!this.idleNotified){this.idleNotified=true;this.onIdle();}
            return;
        }
        if(this.timer!==null&&this.due<=due&&(!this.hints.size||this.due<=now+1))return;
        this._clear();this.due=due;
        this.timer=this.schedule(Math.max(1,Math.ceil(due-now)),()=>{
            this.timer=null;this.due=null;return this._run();
        });
    }
    async _run(){
        if(!this.enabled||this.busy)return;
        this.busy=true;
        const epoch=this.epoch;
        const current=()=>this.enabled&&this.epoch===epoch;
        try{
            const now=this.clock();
            for(const [key,until] of this.retired)if(until<=now)this.retired.delete(key);
            const running=this._running();
            // Urgent hints lead, but a continuous hint stream cannot starve
            // already-running tasks. Alternate with an overdue sample batch.
            const poll=!this.hints.size||(running.length>0&&now>=this.lastPoll+this.interval&&this.lastRunWasHint);
            const hints=poll?[]:[...this.hints].slice(0,4);
            const ids=poll?running:hints.map(([id])=>id);
            this.lastRunWasHint=!poll;
            for(const [id] of hints)this.hints.delete(id);
            this.inFlight=new Set(ids);
            if(poll||!running.length||this.lastPoll===-Infinity)this.lastPoll=now;
            const reasons=new Map(hints);
            const rows=new Map();
            if(poll&&ids.length>4){
                const items=await this.query({state:'in_progress',limit:this.limit});
                if(!current())return;
                for(const item of items??[])if(this.inFlight.has(item?.id))rows.set(item.id,item);
                // A missing bulk result is not a completion. Recheck exact ID.
                for(const id of ids)if(!rows.has(id)&&this.inFlight.has(id)&&!this.hints.has(id)&&this.hints.size<this.limit)this.hints.set(id,'changed');
            }else{
                const results=await Promise.all(ids.map(id=>this.query({id})));
                if(!current())return;
                for(let i=0;i<ids.length;i++){
                    const item=(results[i]??[]).find(x=>x?.id===ids[i]);
                    rows.set(ids[i],item??null);
                }
            }
            for(const [id,item] of rows){
                if(!current()||!this.inFlight.has(id))continue;
                const old=this.records.get(id);
                const normalized=normalizeDownload(item,old?.sample,{now:this.clock(),wall:this.wallClock(),interval:this.interval});
                if(!normalized){this.records.delete(id);continue;}
                const {data,sample,terminal}=normalized;
                if(old&&old.sample.activityId!==data.activityId&&reasons.get(id)!=='created'){
                    this.records.delete(id);continue;
                }
                const prior=old?.sample.activityId===data.activityId?old:null;
                if(this.retired.has(data.activityId)||(!prior&&terminal&&reasons.get(id)!=='created'))continue;
                if(!prior&&!terminal&&this.records.size>=this.limit)continue;
                const signature=JSON.stringify(data);
                const renew=data.state==='running'&&prior&&this.clock()-prior.sentAt>=15000;
                if(prior&&signature===prior.signature&&!renew){
                    if(this.inFlight.has(id))this.records.set(id,{...prior,sample});continue;
                }
                const seq=(prior?.seq??0)+1;
                // Filename is not in the normalized record or signature. Only the
                // authenticated worker may conditionally forward it to the local Host.
                const ack=await this.publish({...data,seq},item.filename);
                if(!current())return;
                if(!ack||ack.accepted!==true||ack.seq!==seq)throw Error('UNAVAILABLE');
                if(!this.inFlight.has(id))continue;
                if(terminal){
                    this.records.delete(id);
                    if(this.retired.size>=128)this.retired.delete(this.retired.keys().next().value);
                    this.retired.set(data.activityId,this.clock()+120000);
                }else this.records.set(id,{sample,seq,signature,sentAt:this.clock()});
            }
        }catch{
            if(current()){this.stop();this.onError('UNAVAILABLE');}
        }finally{
            this.inFlight.clear();this.busy=false;this._arm();
        }
    }
    stop(){
        this.enabled=false;this.epoch++;this._clear();
        this.records.clear();this.hints.clear();this.retired.clear();this.inFlight.clear();
        if(!this.idleNotified){this.idleNotified=true;this.onIdle();}
    }
}
