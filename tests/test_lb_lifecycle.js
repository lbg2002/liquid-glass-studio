import {BridgeCore} from '../extension/island/bridge/core.js';
function ok(v,m){if(!v)throw Error(m);}
let live=0,started=0,stopped=0,destroyed=0,resolve,ctx;
const scope=()=>{live++;return {active:true,destroy(){if(this.active){this.active=false;live--;}}};};
const tick=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
const prefs={enabled:true,adapters:['browser.chrome'],power:'auto',prefs:{v:1,apps:{}}};
const c=new BridgeCore({newScope:scope,eligibility:()=>({ok:true}),loaders:{browserDownloads:async()=>{
    return async(_d,x)=>{ctx=x;return {start(){started++;return new Promise(r=>{resolve=r;});},stop(){stopped++;},destroy(){destroyed++;}};};
}}});
c.configure({...prefs,enabled:false});ok(live===0,'disabled');
c.configure(prefs);c.configure(prefs);await tick();
ok(live===1&&started===1,'single start');
c.setSuspended(true);ok(live===0&&!ctx.current()&&stopped===1&&destroyed===1,'suspend invalidates');
resolve();await tick();ok(c.status().length===0,'late completion');
c.setSuspended(false);await tick();ok(started===2&&live===1,'new epoch');
c.destroy();c.destroy();resolve();await tick();ok(live===0&&destroyed===2,'double destroy');
let attempts=0;
const bad=new BridgeCore({newScope:scope,eligibility:()=>({ok:true}),loaders:{browserDownloads:()=>{attempts++;throw Error('fail');}}});
bad.configure(prefs);await tick();ok(live===0&&bad.status()[0].state==='failed','failure isolated');
for(let i=0;i<100;i++)bad.configure(prefs);ok(attempts===1,'no focus retry');
bad.destroy();
const empty=new BridgeCore({newScope:scope});
for(let i=0;i<100;i++){empty.configure(prefs);empty.configure({...prefs,enabled:false});}
ok(live===0,'missing component no scope');empty.destroy();
print('LB_LIFECYCLE_OK');
