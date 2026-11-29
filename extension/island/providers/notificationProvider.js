import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as MessageTray from 'resource:///org/gnome/shell/ui/messageTray.js';

import {classifyNotificationApp} from '../islandLogic.js';

const FRESH_MS = 6500;
const PINNED_FRESH_MS = 12000;

export class NotificationProvider {
    constructor({onChanged, onIncomingNotification, onActivateWindow} = {}) {
        this._onChanged = onChanged;
        this._onIncomingNotification = onIncomingNotification;
        this._onActivateWindow = onActivateWindow;
        this._running = false;
        this._suppressBanner = true;
        this._pinnedApps = [];
        this._mutedApps = [];

        this._traySignals = [];
        this._sourceSignals = new Map(); // Source -> { addId, remId, destroyId, policyId }
        this._items = new Map();         // notifId -> record
        this._nextId = 1;
        this._freshTimerId = 0;
        this._savedBannerBlocked = false;
        this._hasSavedBannerBlocked = false;
    }

    start({suppressBanner = true} = {}) {
        this._suppressBanner = Boolean(suppressBanner);
        if (this._running)
            return;
        this._running = true;

        const tray = Main.messageTray;
        if (!tray)
            return;

        if ('bannerBlocked' in tray) {
            if (!this._hasSavedBannerBlocked) {
                this._savedBannerBlocked = Boolean(tray._bannerBlocked);
                this._hasSavedBannerBlocked = true;
            }
            tray.bannerBlocked = this._suppressBanner ? true : this._savedBannerBlocked;
        }

        this._traySignals.push(
            tray.connect('source-added', (_t, source) => this._attachSource(source)),
            tray.connect('source-removed', (_t, source) => this._detachSource(source)),
        );

        for (const source of tray.getSources())
            this._attachSource(source, true);
    }

    setSuppressBanner(enabled) {
        this._suppressBanner = Boolean(enabled);
        const tray = Main.messageTray;
        if (this._running && tray && 'bannerBlocked' in tray) {
            tray.bannerBlocked = this._suppressBanner ? true : this._savedBannerBlocked;
        }
    }

    setAppRules({pinnedApps = [], mutedApps = []} = {}) {
        const nextPinned = Array.isArray(pinnedApps) ? pinnedApps.map(String) : [];
        const nextMuted = Array.isArray(mutedApps) ? mutedApps.map(String) : [];
        const samePinned = JSON.stringify(this._pinnedApps) === JSON.stringify(nextPinned);
        const sameMuted = JSON.stringify(this._mutedApps) === JSON.stringify(nextMuted);
        if (samePinned && sameMuted)
            return;
        this._pinnedApps = nextPinned;
        this._mutedApps = nextMuted;
        this._rescheduleFreshTimer();
        this._emit();
    }

    _ruleForRecord(rec) {
        return classifyNotificationApp(
            [rec.desktopEntry, rec.source?.policy?.id, rec.appName],
            this._pinnedApps,
            this._mutedApps,
        );
    }

    _isBannerEligible(rec, rule) {
        if (rule === 'muted')
            return false;
        if (rule === 'pinned')
            return true;
        const notif = rec.notification;
        if (!notif)
            return true;
        const urgency = notif.urgency;
        const Urgency = MessageTray.Urgency;
        if (Urgency && urgency === Urgency.LOW)
            return false;
        const sourceShowBanners = rec.source?.policy?.showBanners;
        if (sourceShowBanners === false && (!Urgency || urgency !== Urgency.CRITICAL))
            return false;
        return true;
    }

    _attachSource(source, existing = false) {
        if (!source || this._sourceSignals.has(source))
            return;

        const addId = source.connect('notification-added', (_s, notification) => {
            this._onNotificationAdded(source, notification, false);
        });
        const reqId = source.connect('notification-request-banner', (_s, notification) => {
            this._onRequestBanner(source, notification);
        });
        const remId = source.connect('notification-removed', (_s, notification) => {
            this._removeNotification(notification);
        });
        const destroyId = source.connect('destroy', () => {
            this._detachSource(source);
        });

        this._sourceSignals.set(source, {addId, reqId, remId, destroyId});

        for (const notification of source.notifications ?? [])
            this._onNotificationAdded(source, notification, existing);
    }

    _detachSource(source) {
        const sigs = this._sourceSignals.get(source);
        if (sigs) {
            if (sigs.addId)
                source.disconnect(sigs.addId);
            if (sigs.reqId)
                source.disconnect(sigs.reqId);
            if (sigs.remId)
                source.disconnect(sigs.remId);
            if (sigs.destroyId)
                source.disconnect(sigs.destroyId);
            this._sourceSignals.delete(source);
        }

        let changed = false;
        for (const [id, rec] of [...this._items.entries()]) {
            if (rec.source === source) {
                this._cleanupRecord(rec);
                this._items.delete(id);
                changed = true;
            }
        }
        if (changed) {
            this._rescheduleFreshTimer();
            this._emit();
        }
    }

    _onNotificationAdded(source, notification, isExisting) {
        if (!notification || !this._running)
            return;
        for (const rec of this._items.values()) {
            if (rec.notification === notification)
                return;
        }

        const readNotif = () => ({
            title: (notification.title || source.title || '通知').trim(),
            body: (notification.body || '').replace(/\s+/g, ' ').trim(),
            appName: (source.title || '系统通知').trim(),
            gicon: notification.gicon || source.icon || null,
            iconName: notification.iconName || 'preferences-system-notifications-symbolic',
            desktopEntry: source.policy?.id || source.app?.get_id?.() || '',
            actions: (notification.actions || []).slice(0, 3).map((act, idx) => ({
                id: String(idx),
                label: (act.label || '').trim() || `操作 ${idx + 1}`,
                action: act,
            })),
        });

        const initial = readNotif();
        const initialRule = classifyNotificationApp(
            [initial.desktopEntry, source.policy?.id, initial.appName],
            this._pinnedApps,
            this._mutedApps,
        );
        const now = Date.now();
        const id = `notif:${this._nextId++}`;
        const freshWindowMs = initialRule === 'muted' ? 0 : (initialRule === 'pinned' ? PINNED_FRESH_MS : FRESH_MS);
        const freshUntilMs = isExisting || freshWindowMs === 0 ? 0 : now + freshWindowMs;

        const rec = {
            id,
            source,
            notification,
            ...initial,
            timestamp: now,
            freshUntilMs,
            bannerShown: false,
            bannerAtMs: 0,
            sigIds: [],
        };

        const syncFromNotification = () => {
            if (!this._items.has(id))
                return;
            Object.assign(rec, readNotif());
            this._emit();
        };

        rec.sigIds.push(
            notification.connect('notify', syncFromNotification),
            notification.connect('action-added', syncFromNotification),
            notification.connect('action-removed', syncFromNotification),
            notification.connect('destroy', () => {
                this._removeNotification(notification);
            }),
        );

        this._items.set(id, rec);
        this._rescheduleFreshTimer();
        this._emit();
        if (!isExisting && this._isBannerEligible(rec, initialRule)) {
            rec.bannerShown = true;
            rec.bannerAtMs = now;
            this._onIncomingNotification?.(id);
        }
    }

    _onRequestBanner(_source, notification) {
        if (!notification || !this._running)
            return;
        for (const [id, rec] of this._items.entries()) {
            if (rec.notification !== notification)
                continue;
            const rule = this._ruleForRecord(rec);
            if (!this._isBannerEligible(rec, rule))
                return;
            const now = Date.now();
            const winMs = rule === 'pinned' ? PINNED_FRESH_MS : FRESH_MS;
            rec.freshUntilMs = now + winMs;
            this._rescheduleFreshTimer();
            Object.assign(rec, {
                title: (notification.title || rec.source?.title || '通知').trim(),
                body: (notification.body || '').replace(/\s+/g, ' ').trim(),
            });
            this._emit();
            if (!rec.bannerShown || (now - (rec.bannerAtMs || 0) > 250 && !notification.acknowledged)) {
                rec.bannerShown = true;
                rec.bannerAtMs = now;
                this._onIncomingNotification?.(id);
            }
            return;
        }
    }

    _cleanupRecord(rec) {
        try {
            if (rec.notification && Array.isArray(rec.sigIds)) {
                for (const sid of rec.sigIds) {
                    if (sid)
                        rec.notification.disconnect(sid);
                }
            }
        } catch (_e) {
            // ignore already destroyed notification
        }
        rec.sigIds = [];
    }

    _removeNotification(notification) {
        let removed = false;
        for (const [id, rec] of [...this._items.entries()]) {
            if (rec.notification === notification) {
                this._cleanupRecord(rec);
                this._items.delete(id);
                removed = true;
            }
        }
        if (removed) {
            this._rescheduleFreshTimer();
            this._emit();
        }
    }

    _rescheduleFreshTimer() {
        if (this._freshTimerId) {
            GLib.source_remove(this._freshTimerId);
            this._freshTimerId = 0;
        }
        if (!this._running)
            return;

        const now = Date.now();
        let nextDelay = 0;
        for (const rec of this._items.values()) {
            if (rec.freshUntilMs > now) {
                const rem = rec.freshUntilMs - now;
                if (nextDelay === 0 || rem < nextDelay)
                    nextDelay = rem;
            }
        }
        if (nextDelay > 0) {
            this._freshTimerId = GLib.timeout_add(
                GLib.PRIORITY_DEFAULT,
                Math.max(50, nextDelay + 30),
                () => {
                    this._freshTimerId = 0;
                    const t = Date.now();
                    for (const rec of this._items.values()) {
                        if (rec.freshUntilMs > 0 && rec.freshUntilMs <= t)
                            rec.freshUntilMs = 0;
                    }
                    this._rescheduleFreshTimer();
                    this._emit();
                    return GLib.SOURCE_REMOVE;
                },
            );
        }
    }

    _emit() {
        if (this._running)
            this._onChanged?.(this.getActivities());
    }

    getUnreadCount() {
        let count = 0;
        for (const rec of this._items.values()) {
            if (this._ruleForRecord(rec) !== 'muted')
                count++;
        }
        return count;
    }

    getActivities() {
        const now = Date.now();
        const out = [];
        for (const rec of this._items.values()) {
            const rule = this._ruleForRecord(rec);
            if (rule === 'muted')
                continue;
            const isPinned = rule === 'pinned';
            const isFresh = rec.freshUntilMs > now;
            const baseSource = rec.appName || '系统通知';
            out.push({
                id: rec.id,
                kind: 'notification',
                notifId: rec.id,
                appId: rec.desktopEntry || rec.appName,
                desktopEntry: rec.desktopEntry,
                busName: '',
                trackId: '',
                canSeek: false,
                canControl: false,
                canDismiss: true,
                title: rec.title || rec.appName,
                subtitle: rec.appName && rec.appName !== rec.title ? rec.appName : '系统通知',
                body: rec.body,
                lyric: '',
                nextLyric: '',
                coverUri: '',
                coverPath: '',
                gicon: rec.gicon,
                iconName: rec.iconName,
                accentHex: isPinned ? '#FF453A' : '#FF9F0A',
                sourceLabel: isPinned ? `置顶 · ${baseSource}` : baseSource,
                isPinned,
                playing: false,
                isFresh,
                positionMs: 0,
                durationMs: 0,
                updatedAtMs: rec.timestamp,
                priority: isPinned ? (isFresh ? 95 : 45) : (isFresh ? 90 : 30),
                notifActions: rec.actions.map(a => ({id: a.id, label: a.label})),
            });
        }
        return out;
    }

    activate(notifId) {
        const rec = this._items.get(notifId);
        if (!rec)
            return;
        const app = rec.source?.app;
        const desktopEntry = rec.desktopEntry;
        try {
            rec.notification?.activate();
        } catch (_e) {
            // ignore activation failure on already-closing notification
        }
        if (app) {
            const wins = app.get_windows?.() ?? [];
            if (wins.length > 0) {
                Main.activateWindow(wins[0]);
                return;
            }
        }
        if (desktopEntry)
            this._onActivateWindow?.(desktopEntry);
    }

    invokeAction(notifId, actionIdx) {
        const rec = this._items.get(notifId);
        if (!rec)
            return;
        const entry = rec.actions?.[Number(actionIdx)];
        if (entry?.action && (!rec.notification?.actions || rec.notification.actions.includes(entry.action))) {
            try {
                entry.action.activate();
            } catch (_e) {
                // ignore
            }
        }
    }

    dismiss(notifId) {
        const rec = this._items.get(notifId);
        if (!rec)
            return;
        const notif = rec.notification;
        this._cleanupRecord(rec);
        this._items.delete(notifId);
        this._rescheduleFreshTimer();
        try {
            notif?.destroy(MessageTray.NotificationDestroyedReason.DISMISSED);
        } catch (_e) {
            // ignore
        }
        this._emit();
    }

    clearAll() {
        const entries = [...this._items.entries()]
            .filter(([_id, rec]) => this._ruleForRecord(rec) !== 'muted');
        if (entries.length === 0)
            return;
        for (const [id] of entries)
            this._items.delete(id);
        this._rescheduleFreshTimer();
        for (const [_id, rec] of entries) {
            this._cleanupRecord(rec);
            try {
                rec.notification?.destroy(MessageTray.NotificationDestroyedReason.DISMISSED);
            } catch (_e) {
                // ignore
            }
        }
        this._emit();
    }

    destroy() {
        this._running = false;
        if (this._freshTimerId) {
            GLib.source_remove(this._freshTimerId);
            this._freshTimerId = 0;
        }
        const tray = Main.messageTray;
        if (tray) {
            for (const sid of this._traySignals)
                tray.disconnect(sid);
            if (this._hasSavedBannerBlocked && 'bannerBlocked' in tray)
                tray.bannerBlocked = this._savedBannerBlocked;
        }
        this._hasSavedBannerBlocked = false;
        this._traySignals = [];
        for (const source of [...this._sourceSignals.keys()])
            this._detachSource(source);
        for (const rec of this._items.values())
            this._cleanupRecord(rec);
        this._items.clear();
    }
}
