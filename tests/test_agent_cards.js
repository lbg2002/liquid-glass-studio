import {AgentActivityRegistry,validateAgentPayload} from '../extension/island/agentProtocol.js';
import {validateComponents,actionSpec} from '../extension/island/agentCards.js';
function assert(v,m){if(!v)throw Error(m);}
let now=1000,rendered=new Map(),reg;
reg=new AgentActivityRegistry({clock:()=>now,put:(id,p)=>{rendered.set(id,p);return true;},remove:id=>{rendered.delete(id);reg.forget(id,'cleared');return true;}});
const token='a'.repeat(64),other='b'.repeat(64);
const req=(op,id,payload={},t=token)=>reg.run({op,id,payload,token:t});
const create=(id,p)=>req('create',id,{title:'Question',...p});
const result=id=>req('result',id);
assert(create('choice',{interaction:{type:'choice',options:[{id:'yes',label:'Yes'},{id:'no',label:'No'}]}}).ok,'choice');
const rec=rendered.get('agent:choice');
assert(rec.actions.length===2&&result('choice').status==='pending','actions and pending');
assert(!req('update','choice',{title:'changed'}).ok,'immutable');
assert(!req('result','choice',{},other).ok,'wrong token');
assert(!reg.complete('agent:choice','action','unknown',rec.agentGeneration),'invalid action');
assert(!reg.complete('agent:choice','action','yes',rec.agentGeneration+1),'stale callback');
assert(reg.complete('agent:choice','action','yes',rec.agentGeneration),'answer');
assert(result('choice').status==='answered'&&result('choice').action==='yes','retained result');
assert(!reg.complete('agent:choice','action','no',rec.agentGeneration),'one shot');
assert(!create('choice',{}).ok,'no reuse while result retained');
assert(create('reply',{interaction:{type:'input'}}).ok,'input');
const generation=rendered.get('agent:reply').agentGeneration;
assert(!reg.complete('agent:reply','reply','x'.repeat(501),generation),'length');
assert(reg.complete('agent:reply','reply','private reply',generation),'reply');
assert(result('reply').text==='private reply'&&!JSON.stringify(reg.run({op:'list'})).includes('private reply'),'reply privacy');
assert(!req('result','reply',{},other).ok,'reply ownership');
assert(create('approval',{body:'Review only',interaction:{type:'approve'}}).ok,'approve');
assert(reg.complete('agent:approval','action','deny',rendered.get('agent:approval').agentGeneration),'deny');
assert(result('approval').status==='denied','denied');
assert(create('expiry',{interaction:{type:'confirm'},ttlMs:1000}).ok,'expiry');
now+=1001;
assert(!reg.complete('agent:expiry','action','confirm',rendered.get('agent:expiry').agentGeneration),'late click refused');
reg.forget('agent:expiry','expired');assert(result('expiry').status==='timed_out','expired');
assert(create('dismiss',{interaction:{type:'confirm'}}).ok,'dismiss');
reg.forget('agent:dismiss','user');assert(result('dismiss').status==='dismissed','dismissed');
assert(create('card',{components:[{type:'metric',label:'Tests',value:'21/21'},{type:'progress',value:1},{type:'button',id:'done',label:'Done'}]}).ok,'rich card');
assert(rendered.get('agent:card').components.length===3,'components propagated');
assert(reg.complete('agent:card','action','done',rendered.get('agent:card').agentGeneration),'button result');
for(const payload of [{components:[{type:'html',value:'<script>'}]},{components:[{type:'button',id:'x',label:'X',command:'rm'}]},
    {components:[{type:'progress',value:2}]},{interaction:{type:'approve'}},{interaction:{type:'choice',options:[{id:'a',label:'A'},{id:'a',label:'B'}]}}]){
    let failed=false;try{validateAgentPayload({title:'x',...payload});}catch{failed=true;}assert(failed,'reject invalid content');
}
assert(reg.nextResultExpiry()!==null,'one-shot cleanup scheduling');
now+=121000;assert(reg.nextResultExpiry()===null&&!result('choice').ok,'bounded retention and physical prune');
print('AGENT_CARDS_OK');

const checklist=validateAgentPayload({title:'Plan',components:[{type:'checklist',items:[{label:'Tests',done:true},{label:'Build',done:false}]}]});
assert(checklist.components[0].items.length===2,'checklist validation');
let badChecklist=false;try{validateAgentPayload({title:'Bad',components:[{type:'checklist',items:[{label:'X',done:'yes'}]}]});}catch{badChecklist=true;}
assert(badChecklist,'reject nonboolean checklist');
print('AGENT_CHECKLIST_OK');

const fieldsForTest = [{id:'code',label:'代码'},{id:'paper',label:'论文'}];
for (const type of ['multi','form']) {
    assert(create(type,{interaction:{type,options:fieldsForTest}}).ok,'create '+type);
    const full='agent:'+type, generation=rendered.get(full).agentGeneration;
    const submit=value=>reg.complete(full,'action',value,generation);
    assert(!submit('code')&&!submit([])&&!submit({code:'a'}),'no implicit answer');
    assert(!submit(['code','code'])&&!submit(['other']),'unknown or repeated');
    assert(result(type).status==='pending','wait for explicit submit');
    const value=type==='multi'?['code','paper']:{code:'alpha',paper:'beta'};
    assert(submit(value)&&!submit(value),'one shot');
    const r=result(type);
    assert(r.status==='answered'&&JSON.stringify(r.selections||r.fields)===JSON.stringify(value),'native fields');
}
print('MULTI_FORM_OK');
