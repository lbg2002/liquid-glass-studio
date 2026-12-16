import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {ProviderScope,callBus,PROPERTIES} from '../providers/providerScope.js';
import {systemTaskProgress,systemTaskTerminal} from './systemTaskModel.js';
import {BridgeScheduler} from './scheduler.js';

// PackageKit 1.2/1.3 public D-Bus interface. Observe existing transactions only.
const BUS='org.freedesktop.PackageKit',ROOT='/org/freedesktop/PackageKit',TX=BUS+'.Transaction';
const validPath=p=>typeof p==='string'&&/^\/[A-Za-z0-9_]+(?:\/[A-Za-z0-9_]+)*$/.test(p)&&p!==ROOT&&p.length<=256;
export function observeSystemTasks(scope,{put,remove},bus=Gio.DBus.system,uid=Gio.Credentials.new().get_unix_user(),interval=500){
    let owner=null,epoch=0,serial=0,transactions=new Map(),terminal=new Set(),finished=new Set();
    const clock=()=>GLib.get_monotonic_time()/1000;
    const scheduler=new BridgeScheduler({clock,interval,maxPending:32,initialDelay:true,
        schedule:(ms,callback)=>{scope.timer('system-progress',ms,callback);return 'system-progress';},
        cancel:key=>scope.clearTimer(key),
        flushItem:(_key,r)=>{
            if(!scope.active||transactions.get(r.path)!==r||r.owner!==owner)return;
            const fresh=systemTaskProgress(r.props,uid);
            if(!fresh)return;
            r.shown=fresh.progress;
            put({id:r.id,kind:'progress',title:'软件事务',subtitle:fresh.subtitle,progress:fresh.progress,
                sourceLabel:'PackageKit',iconName:'system-software-update-symbolic',priority:38,canDismiss:false,canControl:false,actions:[]},0,false);
        }});
    scope.setSystemTaskInterval=ms=>scheduler.setInterval(ms);
    const clear=()=>{
        for(const rec of transactions.values()){scheduler.drop(rec.path);rec.scope.destroy();remove(rec.id);}
        transactions.clear();finished.clear();for(const id of terminal){scope.clearTimer(id);remove(id);}terminal.clear();
    };
    const drop=path=>{
        const r=transactions.get(path);
        if(!r)return;transactions.delete(path);scheduler.drop(path);r.scope.destroy();remove(r.id);
    };
    const update=(r)=>{
        if(!scope.active||transactions.get(r.path)!==r||r.owner!==owner)return;
        const p=systemTaskProgress(r.props,uid);
        if(!p){
            scheduler.drop(r.path);
            if(r.shown!==null){r.shown=null;remove(r.id);}
            return;
        }
        // null = no rendered card; undefined = rendered with unknown progress.
        // If a burst returns to the displayed value, cancel the queued redraw.
        if(r.shown===p.progress){scheduler.drop(r.path);return;}
        scheduler.put(r.path,r);
    };
    const add=path=>{
        if(transactions.has(path)||finished.has(path)||!owner)return;
        const r={path,owner,id:'system:packagekit:'+(++serial),scope:new ProviderScope(),props:{},shown:null,error:false,revision:0,reading:false,readAgain:false};
        transactions.set(path,r);
        const read=async()=>{
            if(r.reading){r.readAgain=true;return;}
            r.reading=true;
            const rev=++r.revision;
            try{
                const [props]=await callBus(bus,r.owner,path,PROPERTIES,'GetAll',new GLib.Variant('(s)',[TX]),r.scope);
                if(r.scope.active&&rev===r.revision){r.props=props;update(r);}
                else if(r.scope.active&&['Uid','Sender','Role'].some(k=>!Object.hasOwn(r.props,k)))r.readAgain=true;
            }catch{if(r.scope.active&&rev===r.revision)drop(path);}
            finally{r.reading=false;if(r.scope.active&&r.readAgain){r.readAgain=false;void read();}}
        };
        r.scope.subscribe(bus,r.owner,PROPERTIES,'PropertiesChanged',path,TX,(_b,s,_p,_i,_sig,params)=>{
            if(s!==r.owner)return;
            const [iface,changed,invalid]=params.recursiveUnpack();if(iface!==TX)return;
            r.revision++;Object.assign(r.props,changed);
            for(const k of invalid)delete r.props[k];
            update(r);
            if(!systemTaskProgress(r.props,uid)&&(!Object.hasOwn(r.props,'Uid')||!Object.hasOwn(r.props,'Sender')||!Object.hasOwn(r.props,'Role')))void read();
        });
        r.scope.subscribe(bus,r.owner,TX,'ErrorCode',path,null,()=>{r.error=true;});
        r.scope.subscribe(bus,r.owner,TX,'Finished',path,null,(_b,s,_p,_i,_sig,params)=>{
            if(s!==r.owner||transactions.get(path)!==r)return;
            const authorized=systemTaskProgress(r.props,uid)!==null;
            const [exit]=params.deepUnpack();finished.add(path);drop(path);
            if(authorized){
                if(terminal.size>=16){const oldest=terminal.values().next().value;scope.clearTimer(oldest);terminal.delete(oldest);remove(oldest);}
                terminal.add(r.id);
                put({id:r.id,kind:'alert',title:systemTaskTerminal(exit,r.error),sourceLabel:'PackageKit',iconName:'system-software-update-symbolic',priority:34,actions:[],canDismiss:false},0,false);
                scope.timer(r.id,10000,()=>{terminal.delete(r.id);remove(r.id);});
            }
        });
        r.scope.subscribe(bus,r.owner,TX,'Destroy',path,null,()=>drop(path));
        void read();
    };
    const sync=paths=>{
        if(!Array.isArray(paths)||paths.length>32||!paths.every(validPath)){clear();return;}
        const ids=new Set(paths);
        for(const path of finished)if(!ids.has(path))finished.delete(path);
        for(const p of transactions.keys())if(!ids.has(p))drop(p);
        for(const p of ids)add(p);
    };
    const readList=async()=>{
        const current=owner,rev=++epoch;if(!current)return;
        try{
            const [paths]=await callBus(bus,current,ROOT,BUS,'GetTransactionList',null,scope);
            if(scope.active&&owner===current&&rev===epoch)sync(paths);
        }catch{if(scope.active&&rev===epoch)clear();}
    };
    scope.subscribe(bus,BUS,BUS,'TransactionListChanged',ROOT,null,(_b,s,_p,_i,_sig,params)=>{
        if(s!==owner)return;epoch++;sync(params.deepUnpack()[0]);
    });
    const watch=Gio.bus_watch_name_on_connection(bus,BUS,Gio.BusNameWatcherFlags.NONE,
        (_b,_n,o)=>{if(!scope.active)return;clear();owner=o;void readList();},
        ()=>{owner=null;epoch++;clear();});
    scope.defer(()=>{Gio.bus_unwatch_name(watch);owner=null;epoch++;clear();scheduler.destroy();delete scope.setSystemTaskInterval;});
}
