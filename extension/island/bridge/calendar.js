// Shared calendar signal model. Never requests or changes CalendarServer range.
const MAX=256, MAX_REMIND=512, FIVE=300000, DAY=86400000;
const validId=id=>typeof id==='string'&&id.length>0&&id.length<=512&&!id.includes('\0');
const validTime=t=>Number.isSafeInteger(t)&&t>=0&&t<=8640000000000;
function sourceOf(id){return id.split('\n')[0];}
function exactOrSeries(id,target){return id===target||(target.endsWith('\n')&&id.startsWith(target));}
function seriesOf(id){const parts=id.split('\n');return parts.length===3&&parts[0]&&parts[1]&&parts[2]?parts.slice(0,2).join('\n')+'\n':null;}
function midnight(ms){const d=new Date(ms);return d.getHours()===0&&d.getMinutes()===0&&d.getSeconds()===0&&d.getMilliseconds()===0;}
// CalendarServer 50 has no explicit all-day field. Suppress the meeting
// countdown for ambiguous date-only spans; do not claim they are all-day.
export function possibleDateSpan(start,end){return end>start&&midnight(start)&&midnight(end)&&new Date(start).toDateString()!==new Date(end).toDateString();}

export function normalizeSources(values){
    if(!Array.isArray(values)||values.length>64||values.some(v=>!validId(v)||v.includes('\n')))return [];
    return [...new Set(values)].sort();
}

export class SharedCalendar {
    constructor(clock=()=>Date.now(),sources=null,monotonic=clock){
        this.clock=clock;this.monotonic=monotonic;this.owner=null;this.range=null;this.events=new Map();this.reminded=new Map();this.observed=false;
        this.sources=sources===null?null:new Set(normalizeSources(sources));this.pending=null;this.pendingCount=0;
    }
    setOwner(owner){
        if(this.owner===owner)return;
        this.owner=owner;this.range=null;this.events.clear();this.reminded.clear();this.observed=false;this.pending=null;this.pendingCount=0;
    }
    beginRangeRead(){
        if(this.owner&&!this.range){this.pending=[];this.pendingCount=0;}
    }
    _queue(method,value,size){
        if(!this.pending)return false;
        if(this.pendingCount+size>MAX||this.pending.length>=MAX){this.pending=null;this.pendingCount=0;return false;}
        this.pending.push({method,value});this.pendingCount+=size;return true;
    }
    setRange(since,until){
        const next=validTime(since)&&validTime(until)&&until>since&&until-since<=366*86400?[since*1000,until*1000]:null;
        if(this.range&&next&&this.range[0]===next[0]&&this.range[1]===next[1])return;
        const pending=this.pending;
        this.pending=null;this.pendingCount=0;
        this.range=next;this.events.clear();this.observed=false;
        if(next&&pending)for(const {method,value} of pending)this[method](value);
    }
    upsert(rows){
        if(!this.owner||!Array.isArray(rows)||rows.length>MAX){
            this.pending=null;this.pendingCount=0;this.events.clear();this.observed=false;return false;
        }
        // Minimize retained data before either buffering or application.
        const valid=[];
        for(const row of rows){
            if(!Array.isArray(row)||!validId(row[0])||!validTime(row[2])||!validTime(row[3])||row[3]<=row[2])continue;
            const [id,_title,start,end]=row;
            if(this.sources!==null&&(!this.sources.has(sourceOf(id))||id.split('\n').length!==3))continue;
            valid.push([id,'',start,end]);
        }
        if(!valid.length)return false;
        if(!this.range)return this._queue('upsert',valid,valid.length);
        const now=this.clock(),next=new Map(this.events);
        // GNOME 50 emits whole recurrence series; remove each parent once
        // before installing all the instances from the same signal.
        const series=new Set(valid.map(row=>seriesOf(row[0])).filter(Boolean));
        for(const id of next.keys())if(series.has(seriesOf(id))||series.has(id))next.delete(id);
        for(const [id,_title,start,end] of valid){
            const a=start*1000,b=end*1000;
            // No title, description, location or account content retained.
            if(b<=now||b<=this.range[0]||a>=this.range[1])next.delete(id);
            else next.set(id,{id,start:a,end:b});
        }
        if(next.size>MAX){this.events.clear();this.observed=false;return false;}
        this.events=next;this.observed=true;return true;
    }
    remove(ids){
        if(!Array.isArray(ids)||ids.length>MAX){this.events.clear();this.observed=false;this.pending=null;this.pendingCount=0;return;}
        const valid=ids.filter(validId);
        if(!this.range){this._queue('remove',valid,valid.length);return;}
        for(const target of valid)for(const id of this.events.keys())if(exactOrSeries(id,target))this.events.delete(id);
    }
    removeSource(source){
        if(!validId(source)||source.includes('\n'))return;
        if(!this.range){this._queue('removeSource',source,1);return;}
        for(const id of this.events.keys())if(sourceOf(id)===source)this.events.delete(id);
    }
    snapshot(){
        const now=this.clock();
        for(const [id,e] of this.events)if(e.end<=now)this.events.delete(id);
        const tick=this.monotonic();
        for(const [key,until] of this.reminded)if(until<=tick)this.reminded.delete(key);
        if(this.sources?.size===0||!this.owner||!this.range||!this.observed||now<this.range[0]||now>=this.range[1])return {state:'unknown',card:null,remind:false,next:null};
        let next=this.range[1],selected=null,reminderCount=0;
        const sorted=[...this.events.values()].sort((a,b)=>a.start-b.start||a.id.localeCompare(b.id));
        for(const e of sorted){
            if(possibleDateSpan(e.start,e.end)){
                next=Math.min(next,e.start>now?e.start:e.end);
                // Date-only ambiguity is not a meeting. Do not mask timed
                // meetings with a day-long entry or generate midnight toast.
                continue;
            }
            if(e.start>now+FIVE){next=Math.min(next,e.start-FIVE);continue;}
            if(e.start>now){
                next=Math.min(next,e.start);
                const key=e.id+':'+e.start;
                if(!this.reminded.has(key)&&this.reminded.size<MAX_REMIND){
                    // Retain a bounded monotonic dedup history through wall-clock
                    // jumps, with at least one day of grace after the event.
                    this.reminded.set(key,tick+Math.min(367*DAY,Math.max(0,e.end-now)+DAY));
                    reminderCount++;
                }
            }
            next=Math.min(next,e.end);
            if(!selected||e.start<=now&&selected.start>now)selected=e;
        }
        if(!selected)return {state:'observed',card:null,remind:false,next:this.events.size?next:null};
        const upcoming=selected.start>now;
        const common={id:'calendar:shared',kind:'alert',sourceLabel:'日历',
            iconName:'x-office-calendar-symbolic',priority:35,canDismiss:false,canControl:false,actions:[]};
        // Card selection and reminder delivery are independent. A running event
        // must not suppress an upcoming event; coalesce simultaneous reminders.
        const reminderCard=reminderCount?{...common,id:'calendar:shared:reminder',title:reminderCount===1?'会议即将开始':'多项日程即将开始',
            subtitle:reminderCount===1?'五分钟内开始':`五分钟内开始 · ${reminderCount} 项`}:null;
        return {state:'observed',remind:reminderCount>0,reminderCard,next,card:{...common,
            title:upcoming?'会议即将开始':'日程进行中',
            subtitle:upcoming?'五分钟内开始':'共享日历 · 正在进行',
        }};
    }
}
