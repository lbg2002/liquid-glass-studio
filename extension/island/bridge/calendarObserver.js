import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {callBus,PROPERTIES} from '../providers/providerScope.js';
import {SharedCalendar,normalizeSources} from './calendar.js';
const CALENDAR='org.gnome.Shell.CalendarServer',PATH='/org/gnome/Shell/CalendarServer';
export function observeSharedCalendar(scope,sources,{put,remove,remind=()=>{}},{
    bus=Gio.DBus.session,systemBus=Gio.DBus.system,clock=()=>Date.now()
}={}){
    sources=normalizeSources(sources);
    if(!sources.length)return;
    const model=new SharedCalendar(clock,sources,()=>GLib.get_monotonic_time()/1000);
    let owner=null,revision=0,last=null,rangeRead=false,readAgain=false;
    const clear=()=>{scope.clearTimer('shared-next');last=null;remove();};
    const render=()=>{
        if(!scope.active)return;
        scope.clearTimer('shared-next');
        const snap=model.snapshot();
        if(snap.card){
            const signature=JSON.stringify(snap.card);
            if(signature!==last){last=signature;put(snap.card,false);}
            if(snap.reminderCard)remind(snap.reminderCard);
        }else if(last!==null){last=null;remove();}
        if(snap.next!==null)scope.timer('shared-next',Math.max(1,Math.min(2147483000,snap.next-clock())),render);
    };
    const setRange=props=>{
        if(typeof props.Since==='number'&&typeof props.Until==='number')model.setRange(props.Since,props.Until);
        else model.setRange(null,null);
        render();
    };
    const readRange=async()=>{
        if(!owner||!scope.active)return;
        if(rangeRead){readAgain=true;return;}
        rangeRead=true;
        const current=owner,seq=++revision;
        try{
            const [props]=await callBus(bus,current,PATH,PROPERTIES,'GetAll',new GLib.Variant('(s)',[CALENDAR]),scope);
            if(scope.active&&owner===current&&seq===revision)setRange(props);
        }catch{
            if(scope.active&&owner===current&&seq===revision){model.setRange(null,null);render();}
        }finally{
            rangeRead=false;
            if(readAgain&&scope.active){readAgain=false;void readRange();}
        }
    };
    scope.subscribe(bus,CALENDAR,CALENDAR,'EventsAddedOrUpdated',PATH,null,
        (_b,s,_p,_i,_sig,params)=>{if(s!==owner)return;model.upsert(params.recursiveUnpack()[0]);render();});
    scope.subscribe(bus,CALENDAR,CALENDAR,'EventsRemoved',PATH,null,
        (_b,s,_p,_i,_sig,params)=>{if(s!==owner)return;model.remove(params.recursiveUnpack()[0]);render();});
    scope.subscribe(bus,CALENDAR,CALENDAR,'ClientDisappeared',PATH,null,
        (_b,s,_p,_i,_sig,params)=>{if(s!==owner)return;model.removeSource(params.recursiveUnpack()[0]);render();});
    scope.subscribe(bus,CALENDAR,PROPERTIES,'PropertiesChanged',PATH,CALENDAR,
        (_b,s,_p,_i,_sig,params)=>{
            if(s!==owner)return;
            const [iface,changed,invalid]=params.recursiveUnpack();
            if(iface!==CALENDAR)return;
            if(Object.hasOwn(changed,'Since')||Object.hasOwn(changed,'Until')||invalid.some(x=>x==='Since'||x==='Until')){
                revision++;model.setRange(null,null);render();
                if(Object.hasOwn(changed,'Since')&&Object.hasOwn(changed,'Until'))setRange(changed);
                else {model.beginRangeRead();void readRange();}
            }
        });
    const watch=Gio.bus_watch_name_on_connection(bus,CALENDAR,Gio.BusNameWatcherFlags.NONE,
        (_b,_n,current)=>{if(!scope.active)return;owner=current;revision++;model.setOwner(current);model.beginRangeRead();clear();void readRange();},
        ()=>{owner=null;revision++;model.setOwner(null);clear();});
    scope.defer(()=>{Gio.bus_unwatch_name(watch);owner=null;revision++;model.setOwner(null);clear();});
    if(systemBus){
        scope.subscribe(systemBus,'org.freedesktop.login1','org.freedesktop.login1.Manager','PrepareForSleep','/org/freedesktop/login1',null,
            (_b,_s,_p,_i,_sig,params)=>{if(!params.deepUnpack()[0])render();});
        scope.subscribe(systemBus,'org.freedesktop.timedate1',PROPERTIES,'PropertiesChanged','/org/freedesktop/timedate1','org.freedesktop.timedate1',()=>render());
    }
}
