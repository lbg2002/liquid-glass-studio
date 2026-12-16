// Trusted, opt-in private grant source. No polling or persistent process.
// The caller supplies the built-in helper from the installed project,
// never a path from a request, configuration import or external adapter.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {GrantCache} from './grantCache.js';

const grantName=/^[a-f0-9]{32}\.json$/;
export class GrantSource {
    constructor({helper,root=GLib.build_filenamev([GLib.get_user_config_dir(),'liquid-shell','bridge-grants','v1']),onChanged=()=>{}}){
        if(typeof helper!=='string'||!GLib.path_is_absolute(helper))throw Error('INVALID_HELPER');
        this.helper=helper;this.root=Gio.File.new_for_path(root);
        this.parent=this.root.get_parent();this.adapters=[];
        this.parentMonitor=null;this.dirMonitor=null;this.ancestorMonitor=null;this.child=null;this.reloadSource=0;this.closed=false;
        this.cache=new GrantCache({read:ids=>this._read(ids),wallClock:()=>Math.floor(Date.now()/1000),onChanged});
    }
    _cancelMonitor(key){
        const mon=this[key];this[key]=null;
        if(mon){for(const id of [mon.signal,mon.cancelSignal])try{mon.monitor.disconnect(id);}catch{}mon.monitor.cancel();}
    }
    _watch(file,key,callback){
        try{
            const monitor=file.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES,null);
            const signal=monitor.connect('changed',(_m,a,b,event)=>{if(!this.closed&&this.adapters.length)callback(a,b,event);});
            const cancelSignal=monitor.connect('notify::cancelled',()=>{
                if(!this.closed&&this.adapters.length&&this[key]?.monitor===monitor&&monitor.is_cancelled())this._invalidateOnEvent();
            });
            this[key]={monitor,signal,cancelSignal,file};return true;
        }catch{return false;}
    }
    _clearReload(){if(this.reloadSource){GLib.Source.remove(this.reloadSource);this.reloadSource=0;}}
    _invalidateOnEvent(){
        // Revoke synchronously, then coalesce bursts of atomic-write events.
        // The deadline is not reset by another event; no idle poll.
        this.cache.invalidate(false);
        if(this.reloadSource||!this.adapters.length||this.closed)return;
        this.reloadSource=GLib.timeout_add(GLib.PRIORITY_DEFAULT,100,()=>{
            this.reloadSource=0;
            if(!this.closed&&this.adapters.length){this._ensureWatch();this.cache.invalidate();}
            return GLib.SOURCE_REMOVE;
        });
    }
    _watchRoot(){
        this._cancelMonitor('dirMonitor');
        return this._watch(this.root,'dirMonitor',(a,b)=>{
            if(grantName.test(a?.get_basename()??'')||grantName.test(b?.get_basename()??'')||a?.equal(this.root)){
                this._invalidateOnEvent();
            }
        });
    }
    _watchAncestor(){
        this._cancelMonitor('ancestorMonitor');
        let next=this.parent,ancestor=next.get_parent();
        while(ancestor){
            const target=next;
            if(this._watch(ancestor,'ancestorMonitor',(a,b)=>{
                if(a?.equal(target)||b?.equal(target)||a?.equal(ancestor)){
                    this._cancelMonitor('dirMonitor');this._cancelMonitor('parentMonitor');this._cancelMonitor('ancestorMonitor');
                    this._invalidateOnEvent();
                }
            }))return;
            next=ancestor;ancestor=ancestor.get_parent();
        }
    }
    _ensureWatch(){
        if(this.ancestorMonitor?.monitor.is_cancelled())this._cancelMonitor('ancestorMonitor');
        if(!this.ancestorMonitor)this._watchAncestor();
        if(this.parentMonitor?.monitor.is_cancelled()){this._cancelMonitor('parentMonitor');this._cancelMonitor('dirMonitor');}
        if(this.dirMonitor?.monitor.is_cancelled())this._cancelMonitor('dirMonitor');
        if(!this.parentMonitor&&!this._watch(this.parent,'parentMonitor',(a,b)=>{
            if(a?.equal(this.root)||b?.equal(this.root)||a?.equal(this.parent)){
                // Lose authority before opening the replacement directory.
                this._invalidateOnEvent();
                this._watchRoot();
            }
        })){return false;}
        // Keep the nearest existing ancestor watch: a replacement of the
        // parent directory must invalidate the old inode watches too.
        const expected=this.parent.get_parent();
        if(!this.ancestorMonitor?.file.equal(expected))this._watchAncestor();
        if(!this.dirMonitor)return this._watchRoot();
        return true;
    }
    configure(ids){
        if(this.closed)return;
        const next=[...new Set(ids)].sort();
        const changed=JSON.stringify(next)!==JSON.stringify(this.adapters);
        this.adapters=next;
        if(!next.length){
            this.cache.configure([]);this._clearReload();this._cancelChild();
            this._cancelMonitor('dirMonitor');this._cancelMonitor('parentMonitor');this._cancelMonitor('ancestorMonitor');
            return;
        }
        const had=this._watchReady();
        const ready=this._ensureWatch();
        if(changed)this.cache.configure(next);
        else if(!had||!ready)this._invalidateOnEvent();
    }
    refresh(){
        // Manual retry or a trusted pairing change, never periodic.
        if(!this.closed&&this.adapters.length){this._clearReload();this._ensureWatch();this.cache.invalidate();}
    }
    _read(ids){
        if(this.closed||!this.adapters.length||!this._watchReady())
            return Promise.reject(Error('UNAVAILABLE'));
        return new Promise((resolve,reject)=>{
            let process;
            try{
                // Fixed executable and flags; no shell, environment interpolation
                // or credentials in argv. The helper checks owner/mode/dirfd.
                process=Gio.Subprocess.new(['/usr/bin/python3','-I','-B',this.helper,...ids],
                    Gio.SubprocessFlags.STDOUT_PIPE|Gio.SubprocessFlags.STDERR_SILENCE);
            }catch{reject(Error('UNAVAILABLE'));return;}
            const job={process,cancellable:new Gio.Cancellable(),deadline:0,finished:false};
            this.child=job;
            const finish=(error,raw)=>{
                if(job.finished)return;
                job.finished=true;
                if(job.deadline)GLib.Source.remove(job.deadline);
                job.deadline=0;
                if(this.child===job)this.child=null;
                if(error)reject(Error('UNAVAILABLE'));else resolve(raw);
            };
            job.abort=()=>{
                job.cancellable.cancel();
                try{process.force_exit();}catch{}
                finish(true);
            };
            job.deadline=GLib.timeout_add(GLib.PRIORITY_DEFAULT,2000,()=>{
                job.deadline=0;job.abort();return GLib.SOURCE_REMOVE;
            });
            process.communicate_utf8_async(null,job.cancellable,(_p,result)=>{
                if(job.finished)return;
                try{
                    const [ok,stdout]=process.communicate_utf8_finish(result);
                    if(!ok||!process.get_successful()||typeof stdout!=='string'||stdout.length>16384)finish(true);
                    else finish(false,stdout);
                }catch{finish(true);}
            });
        });
    }
    _cancelChild(){this.child?.abort();}
    _watchReady(){return Boolean(this.parentMonitor&&this.dirMonitor&&this.ancestorMonitor&&[this.parentMonitor,this.dirMonitor,this.ancestorMonitor].every(m=>!m.monitor.is_cancelled()));}
    get(adapter,profile){
        if(!this._watchReady())return null;
        return this.cache.get(adapter,profile);
    }
    status(){const state=this.adapters.length&&!this._watchReady()?{state:'unavailable',count:0}:this.cache.status();return {...state,monitors:Number(Boolean(this.parentMonitor))+Number(Boolean(this.dirMonitor))+Number(Boolean(this.ancestorMonitor)),child:Number(Boolean(this.child)),pending:Number(Boolean(this.reloadSource))};}
    destroy(){
        if(this.closed)return;
        this.closed=true;this.adapters=[];
        this.cache.destroy();this._clearReload();this._cancelChild();
        this._cancelMonitor('dirMonitor');this._cancelMonitor('parentMonitor');this._cancelMonitor('ancestorMonitor');
    }
}
