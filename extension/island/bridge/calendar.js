// Shared calendar signal model. Never requests or changes CalendarServer range.
const MAX=256, MAX_REMIND=512, FIVE=300000;
const validId=id=>typeof id==='string'&&id.length>0&&id.length<=512&&!id.includes('\0');
const validTime=t=>Number.isSafeInteger(t)&&t>=0&&t<=8640000000000;
function sourceOf(id){return id.split('\n')[0];}
function exactOrSeries(id,target){return id===target||(target.endsWith('\n')&&id.startsWith(target));}

export function normalizeSources(values){
    if(!Array.isArray(values)||values.length>64||values.some(v=>!validId(v)||v.includes('\n')))return [];
    return [...new Set(values)].sort();
}

export class SharedCalendar {
    constructor(clock=()=>Date.now(),sources=null){
        this.clock=clock;this.owner=null;this.range=null;this.events=new Map();this.reminded=new Map();this.observed=false;
        this.sources=sources===null?null:new Set(normalizeSources(sources));
    }
    setOwner(owner){
        if(this.owner===owner)return;
        this.owner=owner;this.range=null;this.events.clear();this.reminded.clear();this.observed=false;
    }
    setRange(since,until){
        const next=validTime(since)&&validTime(until)&&until>since&&until-since<=366*86400?[since*1000,until*1000]:null;
        if(this.range&&next&&this.range[0]===next[0]&&this.range[1]===next[1])return;
        this.range=next;this.events.clear();this.observed=false;
    }
    upsert(rows){
        if(!this.owner||!this.range||!Array.isArray(rows)||rows.length>MAX)return false;
        const now=this.clock(),next=new Map(this.events);
        for(const row of rows){
            if(!Array.isArray(row)||!validId(row[0])||!validTime(row[2])||!validTime(row[3])||row[3]<=row[2])continue;
            const [id,_title,start,end]=row;
            if(this.sources!==null&&(!this.sources.has(sourceOf(id))||id.split('\n').length!==3))continue;
            const a=start*1000,b=end*1000;
            // No title, description, location or account content retained.
            if(b<=now||b<=this.range[0]||a>=this.range[1])next.delete(id);
            else next.set(id,{id,start:a,end:b});
        }
        if(next.size>MAX){this.events.clear();this.observed=false;return false;}
        this.events=next;this.observed=true;return true;
    }
    remove(ids){
        if(!Array.isArray(ids)||ids.length>MAX)return;
        for(const target of ids)if(validId(target))for(const id of this.events.keys())if(exactOrSeries(id,target))this.events.delete(id);
    }
    removeSource(source){
        if(!validId(source)||source.includes('\n'))return;
        for(const id of this.events.keys())if(sourceOf(id)===source)this.events.delete(id);
    }
    snapshot(){
        const now=this.clock();
        for(const [id,e] of this.events)if(e.end<=now)this.events.delete(id);
        for(const [key,until] of this.reminded)if(until<=now)this.reminded.delete(key);
        if(this.sources?.size===0||!this.owner||!this.range||!this.observed||now<this.range[0]||now>=this.range[1])return {state:'unknown',card:null,remind:false,next:null};
        let next=this.range[1],selected=null,reminderCount=0;
        const sorted=[...this.events.values()].sort((a,b)=>a.start-b.start||a.id.localeCompare(b.id));
        for(const e of sorted){
            if(e.start>now+FIVE){next=Math.min(next,e.start-FIVE);continue;}
            if(e.start>now){
                next=Math.min(next,e.start);
                const key=e.id+':'+e.start;
                if(!this.reminded.has(key)&&this.reminded.size<MAX_REMIND){
                    this.reminded.set(key,e.end);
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
