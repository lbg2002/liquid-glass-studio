import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {ProviderScope} from '../extension/island/providers/providerScope.js';
import {observeSharedCalendar} from '../extension/island/bridge/calendarObserver.js';
const BUS='org.gnome.Shell.CalendarServer',PATH='/org/gnome/Shell/CalendarServer';
const bus=Gio.DBus.session,scope=new ProviderScope(),empty=new ProviderScope();
let now=1000000,reads=0,writes=0,card=null,toasts=0;
const service={get Since(){reads++;return 900;},get Until(){return 3600;},SetTimeRange(){writes++;}};
const xml='<node><interface name="'+BUS+'"><method name="SetTimeRange"><arg type="x" direction="in"/><arg type="x" direction="in"/><arg type="b" direction="in"/></method><property name="Since" type="x" access="read"/><property name="Until" type="x" access="read"/><signal name="EventsAddedOrUpdated"><arg type="a(ssxxa{sv})"/></signal><signal name="EventsRemoved"><arg type="as"/></signal><signal name="ClientDisappeared"><arg type="s"/></signal></interface></node>';
const obj=Gio.DBusExportedObject.wrapJSObject(xml,service);obj.export(bus,PATH);
const name=Gio.bus_own_name_on_connection(bus,BUS,Gio.BusNameOwnerFlags.NONE,null,null);
const loop=new GLib.MainLoop(null,false);
const sleep=ms=>new Promise(resolve=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{resolve();return GLib.SOURCE_REMOVE;}));
function ok(v,m){if(!v)throw Error(m);}
async function until(fn,msg){for(let i=0;i<100;i++){if(fn())return;await sleep(20);}throw Error(msg);}
const emit=rows=>obj.emit_signal('EventsAddedOrUpdated',new GLib.Variant('(a(ssxxa{sv}))',[rows]));
const row=(id,start=1100,end=1300)=>[id,'PRIVATE TITLE',start,end,{}];
const callbacks={put:(value,remind)=>{card=value;if(remind)toasts++;},remove:()=>{card=null;},remind:()=>toasts++};
observeSharedCalendar(empty,[],callbacks,{bus,systemBus:null,clock:()=>now});
let failure=null;
async function run(){
    await sleep(80);ok(reads===0&&empty._cleanups.length===0&&empty._timers.size===0,'empty selection does not subscribe');
    observeSharedCalendar(scope,['selected'],callbacks,{bus,systemBus:null,clock:()=>now});
    await until(()=>reads>0,'range read');await sleep(80);
    ok(!card&&scope._timers.size===0,'cold start no fabricated snapshot');
    emit([row('other\nuid\n')]);await sleep(80);
    ok(!card&&scope._timers.size===0,'unselected source does not schedule timer');
    emit([row('selected\nuid\n')]);await until(()=>card!==null,'selected event');
    ok(toasts===1&&!JSON.stringify(card).includes('PRIVATE'),'private one-shot reminder');
    emit([row('selected\nuid\n')]);await sleep(80);ok(toasts===1,'duplicate no reminder');
    obj.emit_signal('EventsRemoved',new GLib.Variant('(as)',[['selected\nuid\n']]));
    await until(()=>!card,'event removal');
    ok(scope._timers.size===0,'no remaining event timer');
    emit([row('selected\nuid2\n',1150,1500)]);await until(()=>card!==null,'second event');
    obj.emit_signal('ClientDisappeared',new GLib.Variant('(s)',['selected']));
    await until(()=>!card,'source disappearance');
    emit([row('selected\nuid3\n')]);await until(()=>card!==null,'event restored');
    bus.emit_signal(null,PATH,'org.freedesktop.DBus.Properties','PropertiesChanged',new GLib.Variant('(sa{sv}as)',[BUS,{Since:new GLib.Variant('x',1800),Until:new GLib.Variant('x',3600)},[]]));
    await until(()=>!card,'range invalidates view');
    ok(scope._timers.size===0,'range invalidated timer');
    ok(writes===0,'never changes shared range');
    scope.destroy();ok(scope._cleanups.length===0&&scope._timers.size===0,'cleanup');
    print('LB_CALENDAR_DBUS_OK');
}
run().catch(e=>{failure=e;}).finally(()=>loop.quit());
loop.run();
scope.destroy();empty.destroy();Gio.bus_unown_name(name);obj.unexport();
if(failure)throw failure;
