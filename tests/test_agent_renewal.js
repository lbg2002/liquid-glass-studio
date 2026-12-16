import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
function assert(x,m){if(!x)throw Error(m);}
let changes=0,toasts=0;
const p=new DbusActivityProvider({onChanged:()=>changes++,onToastActivity:()=>toasts++});
const loop=new GLib.MainLoop(null,false);
const token='a'.repeat(64),id='test:renewal';
function delay(ms){return new Promise(resolve=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{resolve();return GLib.SOURCE_REMOVE;}));}
function call(op,payload={}){
    return new Promise((resolve,reject)=>{
        Gio.DBus.session.call(Gio.DBus.session.get_unique_name(),'/io/github/lbg2002/LiquidShell/Island',
            'io.github.lbg2002.LiquidShell.Island','AgentActivity',
            new GLib.Variant('(s)',[JSON.stringify({op,id,token,payload})]),null,
            Gio.DBusCallFlags.NO_AUTO_START,3000,null,(conn,res)=>{
                try{resolve(JSON.parse(conn.call_finish(res).deepUnpack()[0]));}catch(e){reject(e);}
            });
    });
}
async function run(){
    assert((await call('create',{kind:'progress',title:'Work',ttlMs:1500,progress:.2})).ok,'create');
    assert(changes===1&&toasts===1,'one initial render');
    const first=p.getActivities()[0].updatedAtMs;
    await delay(300);
    const before=await call('result');
    assert((await call('update',{ttlMs:1500,progress:.2})).ok,'renew');
    assert(changes===1&&toasts===1,'identical renewal skipped');
    assert((await call('result')).expiresAtMs>before.expiresAtMs,'expiry renewed');
    assert(p.getActivities()[0].updatedAtMs===first,'stable order');
    await delay(300);
    assert((await call('update',{progress:.4})).ok,'changed progress');
    assert(changes===2&&toasts===1,'changed progress renders once without toast');
    assert(p.getActivities()[0].updatedAtMs===first,'changed progress retains order');
    await delay(1100);
    assert((await call('result')).status==='pending','original ttl elapsed but renewal active');
    await delay(550);
    assert((await call('result')).status==='timed_out','renewed ttl expires');
    assert(changes===3&&toasts===1,'one expiry render');
    assert(p.sendDemoActivity()&&p.getActivities().length===1,'enabled service accepts preview');
    print('AGENT_QUIET_RENEWAL_DBUS_OK');
}
function assertDemoOff(){
    assert(!p.sendDemoActivity()&&p.getActivities().length===0,'stopped service rejects preview');
    assert(!p._dbusImpl&&!p._ownerSubId&&!p._dbusNameId&&p._ttlTimers.size===0,'no preview resources');
}
let failure=null;
assertDemoOff();
p.start();
run().catch(e=>{failure=e;}).finally(()=>loop.quit());
loop.run();p.destroy();assertDemoOff();if(failure)throw failure;
