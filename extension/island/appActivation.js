// SPDX-License-Identifier: GPL-3.0-or-later
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {animationStart, matchesDirectWindow, resolveActivationPolicy, uniqueDirectCandidate} from './activationLogic.js';

// One outstanding user click. Passive notification observation never raises
// a window; the original notification owns the action/deep link.
export class AppActivation {
    constructor() {
        this._pending=null;
        this._clone=null;
        this._config={};
        this._power='touch-only';
        this._settings=new Gio.Settings({schema_id:'org.gnome.desktop.interface'});
    }
    configure(config,power) {
        this._config=config||{}; this._power=power;
        if(this._pending && !this._pending.direct &&
            !this._policy(this._pending.desktopId).animate) this.cancel();
        if(this._clone && !this._policy(this._cloneApp).animate) this._clearClone();
    }
    _policy(id) {
        return resolveActivationPolicy(this._config,id,this._power,
            this._settings.get_boolean('enable-animations'));
    }
    observe(desktopId,origin) {
        this.cancel(); this._clearClone();
        if(!desktopId || !origin || !this._policy(desktopId).animate) return;
        const p={desktopId,origin,direct:false,initial:global.display.focus_window,
            mapId:0,focusId:0,timeout:0,idle:0,candidates:new Map()};
        this._pending=p;
        p.focusId=global.display.connect('notify::focus-window',()=>this._checkFocus(p));
        p.mapId=global.window_manager.connect('map',(_wm,actor)=>{
            if(actor.meta_window===global.display.focus_window) this._checkFocus(p,true);
        });
        this._deadline(p,2500);
    }
    _checkFocus(p,mapped=false) {
        if(this._pending!==p) return;
        const win=global.display.focus_window;
        if(!win || (win===p.initial&&!mapped) || win.is_hidden()) return;
        let app=null;
        try {app=Shell.WindowTracker.get_default().get_window_app(win);} catch {}
        // Exact Shell-resolved desktop identity. Do not guess by app name,
        // WM-class substring, title or a D-Bus payload claiming an app.
        if(!app || app.get_id()!==p.desktopId) { this.cancel(); return; }
        const actor=win.get_compositor_private();
        if(!actor || !actor.mapped) return;
        this._schedule(p,actor,false);
    }
    begin(request,origin,timestamp) {
        this.cancel(); this._clearClone();
        const p={...request,origin,timestamp,direct:true,desktopId:request.desktopEntry,
            mapId:0,focusId:0,timeout:0,idle:0,candidates:new Map(),initial:global.display.focus_window};
        this._pending=p;
        p.focusId=global.display.connect('notify::focus-window',()=>{
            if(this._pending!==p)return;
            const win=global.display.focus_window;
            if(win&&win!==p.initial){
                const actor=win.get_compositor_private();
                if(!matchesDirectWindow(p,this._identity(win))||
                    (p.version===0&&this._uniqueDirect(p)!==actor))this.cancel();
            }
        });
        p.mapId=global.window_manager.connect('map',(_wm,actor)=>this._consider(p,actor,true));
        this._deadline(p,1800);
        p.enumerating=true;
        for(const actor of global.get_window_actors()) this._consider(p,actor,false);
        p.enumerating=false;
        this._checkDirect(p);
    }
    _deadline(p,ms) {
        p.timeout=GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{
            p.timeout=0; if(this._pending===p)this.cancel(); return GLib.SOURCE_REMOVE;
        });
    }
    _identity(win) {
        return {appId:win.get_gtk_application_id(),sender:win.get_gtk_unique_bus_name(),
            path:win.get_gtk_window_object_path(),wayland:win.get_client_type()===Meta.WindowClientType.WAYLAND};
    }
    _consider(p,actor,mapped) {
        if(this._pending!==p||!actor?.meta_window)return;
        const win=actor.meta_window, ident=this._identity(win);
        if(!matchesDirectWindow(p,ident))return;
        let c=p.candidates.get(actor);
        if(!c) {
            c={group:null,ids:[],actorIds:[],mapped:false};
            p.candidates.set(actor,c);
            const check=()=>this._checkDirect(p,actor,c);
            c.actorIds.push(actor.connect('notify::mapped',check));
            c.actorIds.push(actor.connect('destroy',()=>this._drop(p,actor)));
            if(p.version===0) {
                c.group=Gio.DBusActionGroup.get(Gio.DBus.session,p.sender,ident.path);
                c.ids.push(c.group.connect('action-added',check));
                c.ids.push(c.group.connect('action-state-changed',check));
                c.ids.push(c.group.connect('action-removed',check));
                c.group.list_actions();
            }
        }
        c.mapped ||= mapped;
        this._checkDirect(p,actor,c);
    }
    _uniqueDirect(p) {
        const candidates=[];
        for(const [actor,c] of p.candidates){
            try{
                const win=actor.meta_window;
                if(!win)continue;
                let state=null;
                if(p.version===0){
                    const value=c.group?.has_action('pinplan-desktop')?c.group.get_action_state('pinplan-desktop'):null;
                    if(value?.get_type_string()==='(ssbb)')state=value.deepUnpack();
                }
                candidates.push({key:actor,identity:{...this._identity(win),mapped:Boolean(actor.mapped),hidden:win.is_hidden()},state});
            }catch{}
        }
        return uniqueDirectCandidate(p,candidates);
    }
    _checkDirect(p,actor,_c) {
        if(this._pending!==p||p.enumerating)return;
        const unique=this._uniqueDirect(p);
        if(unique)this._schedule(p,unique,true);
    }
    _schedule(p,actor,direct) {
        if(p.idle)return;
        p.idle=GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE,()=>{
            p.idle=0;
            if(this._pending!==p)return GLib.SOURCE_REMOVE;
            // A new matching actor or unknown action state may have appeared.
            // Leave the bounded request alive until another signal or deadline.
            if(direct&&this._uniqueDirect(p)!==actor){this._checkDirect(p);return GLib.SOURCE_REMOVE;}
            try {
                const win=actor.meta_window;
                if(!win||!actor.mapped||win.is_hidden())return GLib.SOURCE_REMOVE;
                if(direct) {
                    if(this._uniqueDirect(p)!==actor)return GLib.SOURCE_REMOVE;
                    Main.activateWindow(win,p.timestamp);
                    win.unset_demands_attention();
                } else if(global.display.focus_window!==win)return GLib.SOURCE_REMOVE;
                this._animate(actor,p.origin,p.desktopId);
            } catch(e) {console.debug('Island activation: '+e.message);}
            finally {this.cancel();}
            return GLib.SOURCE_REMOVE;
        });
    }
    _animate(actor,origin,id) {
        const policy=this._policy(id);
        if(!policy.animate||!origin||!actor.mapped)return;
        const win=actor.meta_window;
        // Target final frame, not the transient scaled Dock actor rectangle.
        const rect=win?.get_frame_rect();
        if(!rect)return;
        const start=animationStart(origin,rect,policy.style);
        if(!start)return;
        this._clearClone();
        const clone=new Clutter.Clone({source:actor,reactive:false,width:rect.width,height:rect.height,...start});
        this._clone=clone; this._cloneApp=id;
        Main.uiGroup.add_child(clone);
        this._cloneSource=actor;
        this._cloneSourceId=actor.connect('destroy',()=>this._clearClone());
        clone.ease({x:rect.x,y:rect.y,scale_x:1,scale_y:1,opacity:0,
            duration:policy.duration,mode:Clutter.AnimationMode.EASE_OUT_CUBIC,
            onStopped:()=>{if(this._clone===clone)this._clearClone();}});
    }
    _clearClone() {
        const clone=this._clone,source=this._cloneSource,id=this._cloneSourceId;
        this._clone=null; this._cloneSource=null; this._cloneSourceId=0;
        if(source&&id){try{source.disconnect(id);}catch{}}
        if(clone)clone.destroy();
    }
    _drop(p,actor) {
        const c=p.candidates.get(actor); if(!c)return;
        p.candidates.delete(actor);
        for(const id of c.ids){try{c.group.disconnect(id);}catch{}}
        for(const id of c.actorIds){try{actor.disconnect(id);}catch{}}
        if(this._pending===p)this._checkDirect(p);
    }
    cancel() {
        const p=this._pending;this._pending=null;if(!p)return;
        if(p.mapId)global.window_manager.disconnect(p.mapId);
        if(p.focusId)global.display.disconnect(p.focusId);
        if(p.timeout)GLib.Source.remove(p.timeout);
        if(p.idle)GLib.Source.remove(p.idle);
        for(const a of [...p.candidates.keys()])this._drop(p,a);
    }
    destroy(){this.cancel();this._clearClone();}
}
