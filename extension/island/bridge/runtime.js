import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ProviderScope} from '../providers/providerScope.js';
import {BridgeCore} from './core.js';
import {BridgeScheduler,resolveBridgeInterval} from './scheduler.js';
import {BridgeStore} from './store.js';

// Instantiated only with the opt-in switch. No external endpoint yet.
export class BridgeRuntime {
    constructor(onChanged) {
        this.scope=new ProviderScope();
        this.core=new BridgeCore({newScope:()=>new ProviderScope(),
            clock:()=>GLib.get_monotonic_time()/1000,onChanged});
        this.sleeping=false;
        this.store=new BridgeStore(()=>GLib.get_monotonic_time()/1000);
        this.scheduler=new BridgeScheduler({clock:()=>GLib.get_monotonic_time()/1000,
            schedule:(ms,cb)=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{cb();return GLib.SOURCE_REMOVE;}),
            cancel:id=>GLib.Source.remove(id),flush:()=>{},interval:null});
        this.context={};
        const sync=()=>{const suspended=this.sleeping||Boolean(Main.sessionMode.isLocked||Main.sessionMode.isGreeter);this.core.setSuspended(suspended);this.suspended=suspended;this._schedulePolicy();if(suspended)this.store.clear();};
        this.scope.connect(Main.sessionMode,'updated',sync);
        this.scope.subscribe(Gio.DBus.system,'org.freedesktop.login1','org.freedesktop.login1.Manager',
            'PrepareForSleep','/org/freedesktop/login1',null,(_bus,_sender,_path,_iface,_sig,params)=>{
                this.sleeping=Boolean(params.deepUnpack()[0]);sync();
            });
        sync();
    }
    _schedulePolicy(){
        // One shared scheduler, so apply the slowest selected adapter cap.
        const caps=(this.prefs?.adapters??[]).map(id=>this.prefs?.prefs?.apps?.[id]?.power??'auto');
        const suspended=this.suspended||!this.prefs?.enabled||!caps.length;
        const intervals=(caps.length?caps:['auto']).map(app=>resolveBridgeInterval({...this.context,user:this.prefs?.power,app,suspended}));
        this.scheduler.setInterval(suspended?null:Math.max(...intervals));
    }
    configure(prefs,context={}){this.prefs=prefs;this.context=context;this._schedulePolicy();this.core.configure(prefs);}
    status(){return this.core.status();}
    destroy(){this.core.destroy();this.scheduler.destroy();this.store.clear();this.scope.destroy();}
}
