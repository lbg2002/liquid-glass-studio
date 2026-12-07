import {AgentActivityRegistry,validateAgentPayload} from '../extension/island/agentProtocol.js';
function assert(v,m){if(!v)throw Error(m);}
let now=1000, rendered=new Map();
const a=new AgentActivityRegistry({clock:()=>now,limit:2,put:(id,p)=>{rendered.set(id,p);return true;},remove:id=>rendered.delete(id)});
const token='a'.repeat(64),other='b'.repeat(64),id='xiaote:work';
const req=(op,payload={},key=token,name=id)=>a.run({op,id:name,token:key,payload});
assert(req('create',{title:'working',progress:0,ttlMs:60000}).ok,'create');
assert(!req('create',{title:'overwrite'},other).ok,'collision');
assert(!req('update',{progress:.5},other).ok,'wrong token');
assert(!req('clear',{},other).ok,'wrong token clear');
assert(!req('update',{progress:.2}).ok,'rate limit');
now+=300;
assert(req('update',{progress:.5}).ok,'patch');
assert(rendered.get('agent:'+id).title==='working'&&rendered.get('agent:'+id).progress===.5&&rendered.get('agent:'+id).silent,'partial update silent');
assert(!req('update',{coverPath:'/etc/passwd'}).ok,'no arbitrary file');
assert(!JSON.stringify(a.run({op:'list'})).includes(token),'list redacts tokens');
assert(req('finish',{title:'done'}).ok&&rendered.get('agent:'+id).ttlMs===12000,'finish');
assert(req('clear').ok&&!rendered.size,'clear');
assert(!req('update',{title:'late'}).ok,'missing');
for(const payload of [{title:'x',ttlMs:600001},{title:'x',progress:1.5},{title:'x',accentHex:'red; color:blue'},{title:'x',actions:[]}]){
    let rejected=false;try{validateAgentPayload(payload);}catch{rejected=true;}assert(rejected,'reject malformed payload');
}
assert(req('create',{title:'first'},token,'a').ok&&req('create',{title:'second'},token,'b').ok&&!req('create',{title:'third'},token,'c').ok,'bounded activity count');
a.forget('agent:a');assert(req('create',{title:'third'},token,'c').ok,'expiry cleanup');
print('AGENT_PROTOCOL_OK');
