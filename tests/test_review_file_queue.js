import {FileWorkQueue} from '../extension/island/bridge/fileWorkQueue.js';
function ok(v,m){if(!v)throw Error(m);}
let now=0,id=0;const timers=new Map(),jobs=[],removed=[];
const q=new FileWorkQueue({clock:()=>now,schedule:(ms,cb)=>{timers.set(++id,{at:now+ms,cb});return id;},cancel:i=>timers.delete(i),
    run:(p,e,j)=>new Promise(resolve=>{j.abort=()=>{j.aborted=true;};jobs.push({p,e,j,resolve});}),removed:e=>removed.push(e.id)});
async function advance(ms){now+=ms;for(const [i,t] of [...timers])if(t.at<=now&&timers.delete(i))t.cb();for(let i=0;i<8;i++)await Promise.resolve();}
for(let i=0;i<1000;i++)if(q.add('/'+i,{id:i}))q.touch('/'+i,10,100);
ok(q.entries.size===64&&timers.size===1,'bounded entries and source');
await advance(10);ok(jobs.length===8&&q.jobs.size===8,'bounded queries');
q.touch('/0',10,100);await advance(10);ok(jobs.length===8,'dirty not concurrent');
const first=jobs[0];q.move('/0','/renamed');q.touch('/renamed',0,100);
ok(first.j.aborted&&!q.current('/0',first.e,first.j),'rename cancels old generation');
await advance(1);ok(jobs.length===8,'cancelled query retains slot');
first.resolve();await advance(0);await advance(1);ok(q.jobs.size===8,'slot reused');
q.clear();ok(q.entries.size===0&&timers.size===0,'directory replacement');
for(const j of jobs)j.resolve();await advance(0);
ok(q.jobs.size===0,'settled cancelled jobs');
q.add('/zero',{id:'zero'});q.touch('/zero',null,60);await advance(60);
ok(!q.entries.size&&!timers.size,'incomplete entry expires');
q.destroy();ok(!q.add('/late',{})&&!timers.size,'destroyed queue closed');
print('REVIEW_FILE_QUEUE_OK');
