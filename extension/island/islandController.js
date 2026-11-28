import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { ClockRelocator } from './clockRelocator.js';
import {
    mergeActivities,
    selectPrimaryActivity,
    shouldRelocateClock,
} from './islandLogic.js';
import { IslandView } from './islandView.js';
import { DbusActivityProvider } from './providers/dbusActivityProvider.js';
import { MprisProvider } from './providers/mprisProvider.js';

export class IslandController {
    constructor({onStatsChanged} = {}) {
        this._onStatsChanged = onStatsChanged;
        this._config = null;
        this._effectiveMode = 'touch-only';
        this._preferredId = null;
        this._activities = [];
        this._current = null;

        this._clock = new ClockRelocator();
        this._mpris = new MprisProvider(() => this._recompute(true));
        this._dbus = new DbusActivityProvider(() => this._recompute(true));
        this._view = new IslandView({
            onTogglePlay: () => this._togglePlay(),
            onNext: () => this._nextTrack(),
            onPrevious: () => this._prevTrack(),
            onRaiseApp: () => this._raiseApp(),
            onSeek: targetMs => this._seekTo(targetMs),
            onExpandRefresh: busName => this._mpris.refreshPosition(busName),
            onCycleActivity: delta => this._cycleActivity(delta),
        });
    }

    getStats() {
        return {
            active: Boolean(this._config?.islandEnabled && this._current),
            count: this._activities.length,
            clockRelocated: this._clock.isRelocated,
            currentTitle: this._current?.title || '',
            sourceLabel: this._current?.sourceLabel || '',
            mprisEnabled: Boolean(this._config?.islandEnabled && this._config?.islandEnableMpris),
            dbusApiEnabled: Boolean(this._config?.islandEnabled && this._config?.islandEnableDbusApi),
        };
    }

    update(config, effectiveMode) {
        this._config = config;
        this._effectiveMode = effectiveMode || 'touch-only';

        if (!config?.islandEnabled) {
            this._mpris.destroy();
            this._dbus.destroy();
            this._preferredId = null;
            this._activities = [];
            this._current = null;
            this._clock.sync(false);
            this._view.render({
                config,
                effectiveMode: this._effectiveMode,
                activity: null,
                totalCount: 0,
                currentIndex: 0,
                isClockRelocated: false,
            });
            return;
        }

        if (config.islandEnableMpris)
            this._mpris.start();
        else
            this._mpris.destroy();

        if (config.islandEnableDbusApi)
            this._dbus.start();
        else
            this._dbus.destroy();

        this._recompute(false);
    }

    sendTestActivity() {
        if (!this._config?.islandEnabled)
            return false;
        this._dbus.start();
        return this._dbus.sendDemoActivity();
    }

    _recompute(notifyStats) {
        if (!this._config?.islandEnabled)
            return;

        const mprisList = this._config.islandEnableMpris ? this._mpris.getActivities() : [];
        const dbusList = this._config.islandEnableDbusApi ? this._dbus.getActivities() : [];
        const merged = mergeActivities(mprisList, dbusList);
        const {current, list, index} = selectPrimaryActivity(merged, this._preferredId);

        this._activities = list;
        this._current = current;
        if (!current)
            this._preferredId = null;

        const relocate = shouldRelocateClock(this._config, Boolean(current));
        if (relocate)
            this._clock.sync(true);

        this._view.render({
            config: this._config,
            effectiveMode: this._effectiveMode,
            activity: current,
            totalCount: list.length,
            currentIndex: Math.max(0, index),
            isClockRelocated: relocate,
        });

        if (!relocate)
            this._clock.sync(false);

        if (notifyStats)
            this._onStatsChanged?.(this.getStats());
    }

    _cycleActivity(delta) {
        if (this._activities.length <= 1)
            return;
        const curIdx = Math.max(0, this._activities.findIndex(a => a.id === this._current?.id));
        const nextIdx = (curIdx + delta + this._activities.length) % this._activities.length;
        this._preferredId = this._activities[nextIdx].id;
        this._recompute(true);
    }

    _togglePlay() {
        if (this._current?.busName)
            this._mpris.playPause(this._current.busName);
    }

    _nextTrack() {
        if (this._current?.busName)
            this._mpris.next(this._current.busName);
    }

    _prevTrack() {
        if (this._current?.busName)
            this._mpris.previous(this._current.busName);
    }

    _seekTo(targetMs) {
        if (this._current?.busName)
            this._mpris.seekTo(this._current.busName, targetMs);
    }

    _findMatchingWindow(act) {
        const candidates = [];
        const push = val => {
            if (typeof val === 'string' && val.trim())
                candidates.push(val.trim().toLowerCase().replace(/\.desktop$/, ''));
        };
        push(act.desktopEntry);
        push(act.dbusAppId);
        push(act.appId);
        if (act.busName?.startsWith('org.mpris.MediaPlayer2.'))
            push(act.busName.slice('org.mpris.MediaPlayer2.'.length).split('.')[0]);

        if (candidates.length === 0)
            return null;

        for (const actor of global.get_window_actors()) {
            const win = actor.meta_window;
            if (!win)
                continue;
            const fields = [
                win.get_wm_class?.(),
                win.get_wm_class_instance?.(),
                win.get_gtk_application_id?.(),
            ]
                .filter(Boolean)
                .map(s => s.toLowerCase());

            if (candidates.some(c => fields.some(f => f === c || f.includes(c) || c.includes(f))))
                return win;
        }
        return null;
    }

    _raiseApp() {
        if (!this._current)
            return;
        const win = this._findMatchingWindow(this._current);
        if (win) {
            Main.activateWindow(win);
            return;
        }
        if (this._current.busName)
            this._mpris.raise(this._current.busName);
    }

    destroy() {
        this._mpris.destroy();
        this._dbus.destroy();
        this._view.destroy();
        this._clock.destroy();
        this._activities = [];
        this._current = null;
        this._preferredId = null;
    }
}
