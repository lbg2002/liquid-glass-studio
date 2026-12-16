import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ProviderScope} from '../providers/providerScope.js';
import {BridgeCore} from './core.js';
import {resolveBridgeInterval} from './scheduler.js';
import {ShadowChannel} from './shadowChannel.js';

import {resolveBridgeHelper} from './helperPath.js';

export class BridgeRuntime {
    constructor(onChanged,{provider,extensionPath}){
        this.scope=new ProviderScope();this.provider=provider;this.onChanged=onChanged;
        this.core=new BridgeCore({newScope:()=>new ProviderScope(),
            clock:()=>GLib.get_monotonic_time()/1000,onChanged});
        this.sleeping=false;this.sharing=false;this.channel=null;this.context={};this.prefs=null;
        this.helper=null;this.helperPending=true;
        void resolveBridgeHelper(extensionPath,this.scope.cancellable).then(path=>{
            if(!this.scope.active)return;
            this.helperPending=false;this.helper=path;this._syncChannel();this.onChanged();
        });
        const sync=()=>{this.suspended=this.sleeping||Boolean(Main.sessionMode.isLocked||Main.sessionMode.isGreeter);
            this.core.setSuspended(this.suspended);this._syncChannel();};
        this.scope.connect(Main.sessionMode,'updated',sync);
        this.scope.subscribe(Gio.DBus.system,'org.freedesktop.login1','org.freedesktop.login1.Manager',
            'PrepareForSleep','/org/freedesktop/login1',null,(_bus,_sender,_path,_iface,_sig,params)=>{
                this.sleeping=Boolean(params.deepUnpack()[0]);sync();
            });
        sync();
    }
    _stopChannel(){
        if(!this.channel){this.provider.setBridgeUnavailable(null);return;}
        this.provider.setBridge(null);this.channel.destroy();this.channel=null;this.onChanged();
    }
    _syncChannel(){
        const ids=this.prefs?.adapters??[];
        if(this.suspended||!this.prefs?.enabled||!ids.length){this._stopChannel();return;}
        if(this.helperPending)return;
        if(!this.helper){this.provider.setBridgeUnavailable('helper-unavailable');return;}
        const intervals=ids.map(id=>resolveBridgeInterval({...this.context,user:this.prefs.power,app:this.prefs.prefs?.apps?.[id]?.power??'auto'}));
        if(!this.channel){
            this.channel=new ShadowChannel({helper:this.helper,owner:()=>this.provider.bridgeOwner(),
                emit:(dest,body)=>this.provider.emitBridgeEvent(dest,body),onChanged:this.onChanged});
            this.channel.setSharing(this.sharing);
            this.provider.setBridge(this.channel);
        }
        this.channel.configure(ids,Math.max(...intervals),ids.filter(id=>this.prefs.prefs?.apps?.[id]?.visible===true));
    }
    configure(prefs,context={}){this.prefs=prefs;this.context=context;this.core.configure(prefs);this._syncChannel();}
    setSharing(active){
        this.sharing=Boolean(active);
        this.channel?.setSharing(this.sharing);
    }
    cards(options){return this.channel?.cards(options)??[];}
    reconcile(files,options){return this.channel?.reconcile(files,options)??{cards:[],hidden:new Set()};}
    matchingSessions(){return this.suspended?[]:this.channel?.matchingSessions()??[];}
    status(){return this.channel?.status()??{enabled:false,protocol:1,sessions:0,challenges:0,active:0};}
    destroy(){this._stopChannel();this.core.destroy();this.scope.destroy();}
}
