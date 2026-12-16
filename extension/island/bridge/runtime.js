import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ProviderScope} from '../providers/providerScope.js';
import {BridgeCore} from './core.js';

// Instantiated only with the opt-in switch. No external endpoint yet.
export class BridgeRuntime {
    constructor(onChanged) {
        this.scope=new ProviderScope();
        this.core=new BridgeCore({newScope:()=>new ProviderScope(),
            clock:()=>GLib.get_monotonic_time()/1000,onChanged});
        this.sleeping=false;
        const sync=()=>this.core.setSuspended(this.sleeping||Boolean(Main.sessionMode.isLocked||Main.sessionMode.isGreeter));
        this.scope.connect(Main.sessionMode,'updated',sync);
        this.scope.subscribe(Gio.DBus.system,'org.freedesktop.login1','org.freedesktop.login1.Manager',
            'PrepareForSleep','/org/freedesktop/login1',null,(_bus,_sender,_path,_iface,_sig,params)=>{
                this.sleeping=Boolean(params.deepUnpack()[0]);sync();
            });
        sync();
    }
    configure(prefs){this.core.configure(prefs);}
    status(){return this.core.status();}
    destroy(){this.core.destroy();this.scope.destroy();}
}
