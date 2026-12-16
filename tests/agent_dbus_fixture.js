import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
const seen=new Set();
// Test-only simulated view callbacks, never exported as D-Bus methods.
const p=new DbusActivityProvider(activities=>{
    for(const rec of activities){
        if(seen.has(rec.appId)||!rec.agentGeneration)continue;
        if(ARGV.includes('--approval')&&rec.appId?.startsWith('agent:intentos:')&&['操作确认 · Broker fixture approve','操作确认 · Broker fixture deny'].includes(rec.title)){
            seen.add(rec.appId);
            GLib.timeout_add(GLib.PRIORITY_DEFAULT,350,()=>{p.emitAction(rec.appId,rec.title.endsWith('approve')?'approve':'deny',rec.agentGeneration);return GLib.SOURCE_REMOVE;});
            continue;
        }
        if(!rec.appId?.startsWith('agent:qa:'))continue;
        const id=rec.appId;
        if(!['agent:qa:choice','agent:qa:input','agent:qa:deny','agent:qa:card','agent:qa:dismiss'].includes(id)&&rec.title!=='接下来做什么？')continue;
        seen.add(id);
        GLib.timeout_add(GLib.PRIORITY_DEFAULT,350,()=>{
            if(id==='agent:qa:input')p.emitReply(id,'private-answer',rec.agentGeneration);
            else if(id==='agent:qa:dismiss')p.dismissActivity(id,'user');
            else p.emitAction(id,rec.title==='接下来做什么？'?'paper':id==='agent:qa:deny'?'deny':id==='agent:qa:card'?'done':'second',rec.agentGeneration);
            return GLib.SOURCE_REMOVE;
        });
    }
});
const loop=new GLib.MainLoop(null,false);
p.start();
GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT,45,()=>{loop.quit();return GLib.SOURCE_REMOVE;});
loop.run();p.destroy();
