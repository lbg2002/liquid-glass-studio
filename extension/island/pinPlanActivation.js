// SPDX-License-Identifier: GPL-3.0-or-later
// Only handles explicit user clicks for a registered PinPlan note.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const APP = 'com.github.paperhead.BetterNotes';
const PATH = /^\/com\/github\/paperhead\/BetterNotes\/window\/\d+$/;
const ACTION = 'pinplan-desktop';

export class PinPlanActivation {
    constructor() {
        this._pending = null;
        this._clone = null;
        this._settings = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
    }

    begin(request, origin, timestamp) {
        this.cancel();
        const id = request.appId.slice('pinplan:note:'.length);
        const p = {id, sender: request.sender, origin, timestamp, mapId: 0,
            timeout: 0, idle: 0, candidates: new Map()};
        this._pending = p;
        p.mapId = global.window_manager.connect('map', (_wm, actor) =>
            this._consider(p, actor, true));
        p.timeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1800, () => {
            p.timeout = 0;
            if (this._pending === p) this.cancel();
            return GLib.SOURCE_REMOVE;
        });
        // A previously mapped window may already exist. Hidden windows are
        // never activated until their compositor map/mapped event.
        for (const actor of global.get_window_actors()) this._consider(p, actor, false);
    }

    _consider(p, actor, mapped) {
        if (this._pending !== p || !actor) return;
        const win = actor.meta_window;
        if (!win || win.get_client_type() !== Meta.WindowClientType.WAYLAND ||
            win.get_gtk_application_id() !== APP ||
            win.get_gtk_unique_bus_name() !== p.sender) return;
        const path = win.get_gtk_window_object_path();
        if (!PATH.test(path || '')) return;
        let c = p.candidates.get(actor);
        if (!c) {
            const group = Gio.DBusActionGroup.get(Gio.DBus.session, p.sender, path);
            c = {group, ids: [], actorIds: [], mapped: false};
            p.candidates.set(actor, c);
            const check = () => this._check(p, actor, c);
            c.ids.push(group.connect('action-added', check));
            c.ids.push(group.connect('action-state-changed', check));
            c.actorIds.push(actor.connect('notify::mapped', check));
            c.actorIds.push(actor.connect('destroy', () => this._drop(p, actor)));
            group.list_actions();
        }
        c.mapped ||= mapped;
        this._check(p, actor, c);
    }

    _check(p, actor, c) {
        if (this._pending !== p || p.idle || !c.group.has_action(ACTION)) return;
        const state = c.group.get_action_state(ACTION);
        if (!state || state.get_type_string() !== '(ssbb)') return;
        const [id, role] = state.deepUnpack();
        if (id !== p.id || role !== 'expanded' ||
            !(c.mapped || actor.mapped) || actor.meta_window?.is_hidden()) return;
        p.idle = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            p.idle = 0;
            if (this._pending !== p || !p.candidates.has(actor)) return GLib.SOURCE_REMOVE;
            const win = actor.meta_window;
            if (!win || win.is_hidden()) return GLib.SOURCE_REMOVE;
            // This timestamp belongs to the actual island button click.
            // Shell activation avoids GTK's background activation rejection.
            try {
                Main.activateWindow(win, p.timestamp);
                win.unset_demands_attention();
                this._animate(actor, p.origin);
            } catch (e) {
                console.debug('PinPlan direct activation: '+e.message);
            } finally { this.cancel(); }
            return GLib.SOURCE_REMOVE;
        });
    }

    _animate(actor, origin) {
        // A transient, non-reactive compositor clone; do not override Shell
        // map animations, actor opacity, window placement or Dock geometry.
        if (!origin || !this._settings.get_boolean('enable-animations')) return;
        const [x,y] = actor.get_transformed_position();
        const [w,h] = actor.get_transformed_size();
        if (!(w>0 && h>0)) return;
        this._clearClone();
        const clone = new Clutter.Clone({source:actor, reactive:false,
            x:origin.x, y:origin.y, width:w, height:h,
            scale_x:Math.max(0.05,origin.width/w), scale_y:Math.max(0.05,origin.height/h),
            opacity:225});
        Main.uiGroup.add_child(clone);
        this._clone = clone;
        clone.ease({x,y,scale_x:1,scale_y:1,opacity:0,duration:220,
            mode:Clutter.AnimationMode.EASE_OUT_CUBIC,
            onStopped:()=>{if(this._clone===clone)this._clearClone();}});
    }

    _clearClone() {
        const clone=this._clone;
        this._clone=null;
        if(clone) clone.destroy();
    }

    _drop(p, actor) {
        const c=p.candidates.get(actor);
        if(!c) return;
        p.candidates.delete(actor);
        for(const id of c.ids) c.group.disconnect(id);
        for(const id of c.actorIds) { try { actor.disconnect(id); } catch {} }
    }

    cancel() {
        const p=this._pending;
        this._pending=null;
        if(!p) return;
        if(p.mapId) global.window_manager.disconnect(p.mapId);
        if(p.timeout) GLib.source_remove(p.timeout);
        if(p.idle) GLib.source_remove(p.idle);
        for(const actor of [...p.candidates.keys()]) this._drop(p,actor);
    }

    destroy() { this.cancel(); this._clearClone(); }
}
