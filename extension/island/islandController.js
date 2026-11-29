import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {AppCatalog} from './appCatalog.js';
import {ClockRelocator} from './clockRelocator.js';
import {
    mergeActivities,
    selectPrimaryActivity,
    shouldRelocateClock,
} from './islandLogic.js';
import { IslandView } from './islandView.js';
import { DbusActivityProvider } from './providers/dbusActivityProvider.js';
import { MprisProvider } from './providers/mprisProvider.js';
import { NotificationProvider } from './providers/notificationProvider.js';

export class IslandController {
    constructor({onStatsChanged} = {}) {
        this._onStatsChanged = onStatsChanged;
        this._config = null;
        this._effectiveMode = 'touch-only';
        this._preferredId = null;
        this._activities = [];
        this._current = null;

        this._clock = new ClockRelocator();
        this._catalog = new AppCatalog();
        this._mpris = new MprisProvider(() => this._recompute(true));
        this._dbus = new DbusActivityProvider(() => this._recompute(true));
        this._notifications = new NotificationProvider({
            onChanged: () => this._recompute(true),
            onActivateWindow: desktopEntry => this._activateByDesktopEntry(desktopEntry),
        });
        this._view = new IslandView({
            onTogglePlay: () => this._togglePlay(),
            onNext: () => this._nextTrack(),
            onPrevious: () => this._prevTrack(),
            onRaiseApp: () => this._raiseApp(),
            onSeek: (targetMs, busName) => this._seekTo(targetMs, busName),
            onExpandRefresh: busName => this._mpris.refreshPosition(busName),
            onCycleActivity: delta => this._cycleActivity(delta),
            onActivateNotification: notifId => this._notifications.activate(notifId),
            onInvokeNotifAction: (notifId, idx) => this._notifications.invokeAction(notifId, idx),
            onInvokeDbusAction: (appId, actionId) => this._dbus.emitAction(appId, actionId),
            onDismissActivity: act => this._dismissActivity(act),
            onClearAllNotifications: () => this._notifications.clearAll(),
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
            notificationsEnabled: Boolean(
                this._config?.islandEnabled && this._config?.islandEnableNotifications !== false,
            ),
            unreadNotifications: this._notifications.getUnreadCount(),
            catalogApps: this._catalog.size,
            pinnedRuleCount: (this._config?.islandNotifPinnedApps || []).length,
            mutedRuleCount: (this._config?.islandNotifMutedApps || []).length,
        };
    }

    update(config, effectiveMode) {
        this._config = config;
        this._effectiveMode = effectiveMode || 'touch-only';

        if (!config?.islandEnabled) {
            this._mpris.destroy();
            this._dbus.destroy();
            this._notifications.destroy();
            this._catalog.destroy();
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
                unreadNotifCount: 0,
                isClockRelocated: false,
            });
            return;
        }

        this._catalog.start();

        if (config.islandEnableMpris)
            this._mpris.start();
        else
            this._mpris.destroy();

        if (config.islandEnableDbusApi)
            this._dbus.start();
        else
            this._dbus.destroy();

        if (config.islandEnableNotifications !== false) {
            this._notifications.start({
                suppressBanner: config.islandSuppressSystemBanner !== false,
            });
            this._notifications.setSuppressBanner(config.islandSuppressSystemBanner !== false);
            this._notifications.setAppRules({
                pinnedApps: config.islandNotifPinnedApps,
                mutedApps: config.islandNotifMutedApps,
            });
        } else {
            this._notifications.destroy();
        }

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
        const notifList = this._config.islandEnableNotifications !== false
            ? this._notifications.getActivities()
            : [];
        const merged = mergeActivities(mprisList, dbusList, notifList);
        for (const item of merged) {
            const appEntry = this._catalog.resolve(item);
            if (!appEntry)
                continue;
            if (!item.desktopEntry)
                item.desktopEntry = appEntry.desktopId;
            if (!item.gicon && appEntry.gicon)
                item.gicon = appEntry.gicon;
            if (item.kind === 'mpris' && !item.webMediaSite && !item.dbusEnhanced && appEntry.name)
                item.sourceLabel = appEntry.name;
        }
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
            unreadNotifCount: this._notifications.getUnreadCount(),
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

    _dismissActivity(act) {
        if (!act)
            return;
        if (act.kind === 'notification') {
            this._notifications.dismiss(act.notifId || act.id);
        } else if (act.appId) {
            this._dbus.dismissActivity(act.appId, 'user');
        }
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

    _seekTo(targetMs, busName = null) {
        const target = busName || this._current?.busName;
        if (target)
            this._mpris.seekTo(target, targetMs);
    }

    _activateByDesktopEntry(desktopEntry) {
        if (!desktopEntry)
            return false;
        const win = this._findMatchingWindow({desktopEntry});
        if (win) {
            Main.activateWindow(win);
            return true;
        }
        return this._catalog.launchOrActivate({desktopEntry});
    }

    _findMatchingWindow(act) {
        const candidates = [];
        const skipSegments = new Set(['org', 'com', 'net', 'io', 'app', 'mediaplayer2']);
        const push = val => {
            if (typeof val !== 'string')
                return;
            const norm = val.trim().toLowerCase().replace(/\.desktop$/, '');
            if (norm.length >= 3 && !skipSegments.has(norm))
                candidates.push(norm);
        };
        push(act.desktopEntry);
        push(act.dbusAppId);
        push(act.appId);
        if (act.busName?.startsWith('org.mpris.MediaPlayer2.')) {
            const suffix = act.busName.slice('org.mpris.MediaPlayer2.'.length);
            push(suffix);
            const parts = suffix.split('.').filter(p => p && !/^instance\d+$/i.test(p));
            if (parts.length > 0)
                push(parts[parts.length - 1]);
        }

        const unique = [...new Set(candidates)];
        if (unique.length === 0)
            return null;

        const actors = global.get_window_actors();
        const getFields = win => [
            win.get_wm_class?.(),
            win.get_wm_class_instance?.(),
            win.get_gtk_application_id?.(),
        ]
            .filter(Boolean)
            .map(s => s.toLowerCase());

        for (const actor of actors) {
            const win = actor.meta_window;
            if (!win)
                continue;
            const fields = getFields(win);
            if (unique.some(c => fields.some(f => f === c)))
                return win;
        }

        for (const actor of actors) {
            const win = actor.meta_window;
            if (!win)
                continue;
            const fields = getFields(win);
            if (unique.some(c => fields.some(f => f.endsWith(`.${c}`) || c.endsWith(`.${f}`))))
                return win;
        }
        return null;
    }

    _raiseApp() {
        if (!this._current)
            return;
        if (this._current.kind === 'notification') {
            this._notifications.activate(this._current.notifId || this._current.id);
            return;
        }
        const win = this._findMatchingWindow(this._current);
        if (win) {
            Main.activateWindow(win);
            return;
        }
        if (this._catalog.launchOrActivate(this._current))
            return;
        if (this._current.busName)
            this._mpris.raise(this._current.busName);
    }

    destroy() {
        this._mpris.destroy();
        this._dbus.destroy();
        this._notifications.destroy();
        this._catalog.destroy();
        this._view.destroy();
        this._clock.destroy();
        this._activities = [];
        this._current = null;
        this._preferredId = null;
    }
}
