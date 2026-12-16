// Test the production observer using a mock service on an isolated session bus.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {ProviderScope} from '../extension/island/providers/providerScope.js';
import {observeSystemTasks} from '../extension/island/bridge/systemTasks.js';
const BUS='org.freedesktop.PackageKit',ROOT='/org/freedesktop/PackageKit',TX=BUS+'.Transaction';
const bus=Gio.DBus.session,scope=new ProviderScope(),rows=new Map();
const ownUid=1234,good='/tx_good',bad='/tx_other';
let paths=[good,bad],calls=0,updates=0;
const root=Gio.DBusExportedObject.wrapJSObject('<node><interface name="'+BUS+'"><method name="GetTransactionList"><arg type="as" direction="out"/></method><signal name="TransactionListChanged"><arg type="as"/></signal></interface></node>',{GetTransactionList(){calls++;return paths;}});
root.export(bus,ROOT);
const txXml='<node><interface name="'+TX+'"><property name="Uid" type="u" access="read"/><property name="Sender" type="s" access="read"/><property name="Role" type="u" access="read"/><property name="Percentage" type="u" access="read"/><signal name="Finished"><arg type="u"/><arg type="u"/></signal><signal name="ErrorCode"><arg type="u"/><arg type="s"/></signal><signal name="Destroy"/></interface></node>';
function object(path,uid){
    const props={Uid:uid,Sender:':1.7',Role:1,Percentage:101};
    const obj=Gio.DBusExportedObject.wrapJSObject(txXml,props);obj.export(bus,path);
    return {obj,props};
}
const a=object(good,ownUid),b=object(bad,999);
const name=Gio.bus_own_name_on_connection(bus,BUS,Gio.BusNameOwnerFlags.NONE,null,null);
const loop=new GLib.MainLoop(null,false);
function sleep(ms){return new Promise(resolve=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{resolve();return GLib.SOURCE_REMOVE;}));}
function ok(v,m){if(!v)throw Error(m);}
async function until(test,msg){for(let i=0;i<100;i++){if(test())return;await sleep(30);}throw Error(msg);}
observeSystemTasks(scope,{put:card=>{rows.set(card.id,card);updates++;},remove:id=>rows.delete(id)},bus,ownUid);
let failure=null;
async function run(){
    await until(()=>rows.size===1,'initial read-only own-user card');
    ok([...rows.values()][0].progress===undefined,'unknown percentage');
    scope.setSystemTaskInterval(1000);
    const before=updates;
    // Every 50ms for 1s: a resetting debounce never emits until the end.
    for(let i=1;i<=20;i++){
        a.props.Percentage=i;
        a.obj.emit_property_changed('Percentage',new GLib.Variant('u',i));
        await sleep(50);
    }
    ok(updates>before,'bounded coalescing during uninterrupted signals');
    scope.setSystemTaskInterval(500);
    await until(()=>[...rows.values()][0]?.progress===.2,'latest value');
    const change=(key,n)=>{
        a.props[key]=n;
        a.obj.emit_property_changed(key,new GLib.Variant('u',n));
    };
    change('Percentage',29);
    await until(()=>[...rows.values()][0]?.subtitle==='29%','exact integer subtitle');
    const unchanged=updates;
    change('Percentage',29);
    await sleep(100);
    ok(!scope._timers.has('system-progress')&&updates===unchanged,'same projection stays idle');
    change('Percentage',57);
    await until(()=>scope._timers.has('system-progress'),'changed value is queued');
    change('Percentage',29);
    await until(()=>!scope._timers.has('system-progress'),'old projection cancels queued work');
    ok(updates===unchanged,'cancelled pending value never rendered');
    change('Uid',999);
    await until(()=>!rows.size,'foreign user removes even identical progress');
    change('Uid',ownUid);
    await until(()=>[...rows.values()][0]?.subtitle==='29%','re-eligible projection shown again');
    a.obj.emit_signal('Finished',new GLib.Variant('(uu)',[1,100]));
    await until(()=>[...rows.values()][0]?.title==='软件事务完成','explicit terminal');
    const finalCount=updates;
    root.emit_signal('TransactionListChanged',new GLib.Variant('(as)',[paths]));
    a.obj.emit_signal('Finished',new GLib.Variant('(uu)',[1,100]));
    await sleep(650);
    ok(updates===finalCount&&rows.size===1,'duplicate terminal ignored');
    paths=[];root.emit_signal('TransactionListChanged',new GLib.Variant('(as)',[paths]));
    await sleep(100);
    Gio.bus_unown_name(name);
    await until(()=>rows.size===0,'owner disappearance clears terminal');
    ok(scope._timers.size===0,'owner disappearance cancels deadline');
    scope.destroy();
    ok(scope._cleanups.length===0,'scope cleanup');
    ok(calls>=1,'existing list queried');
    print('LB_SYSTEM_DBUS_OK');
}
run().catch(e=>{failure=e;}).finally(()=>loop.quit());
loop.run();
scope.destroy();root.unexport();a.obj.unexport();b.obj.unexport();
if(failure)throw failure;
