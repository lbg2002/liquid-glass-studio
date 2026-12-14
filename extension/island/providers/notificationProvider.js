import GLib from 'gi://GLib';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as MessageTray from 'resource:///org/gnome/shell/ui/messageTray.js';

import {
    classifyNotificationApp, extractOtpCode, groupNotificationsByApp, isMeetingContext,
    matchesBreakthroughKeyword,
} from '../islandLogic.js';
import {
    installBannerGuard, syncBannerSuppression, uninstallBannerGuard,
} from '../bannerGuard.js';

const FRESH_MS = 6500;
const PINNED_FRESH_MS = 12000;
const MAX_HISTORY = 15;
const DEFAULT_KEYWORDS = ['紧急', '取件码', '验证码', '@所有人'];

export class NotificationProvider {
    constructor({onChanged, onIncomingNotification, onActivateWindow, onBeforeActivate} = {}) {
        this._onChanged = onChanged;
        this._onIncomingNotification = onIncomingNotification;
        this._onActivateWindow = onActivateWindow;
        this._onBeforeActivate = onBeforeActivate;
        this._running = false;
        this._suppressBanner = true;
        this._pinnedApps = [];
        this._mutedApps = [];
        this._features = {
            otpCopy: true, groupByApp: true, enableHistory: true,
            keywords: DEFAULT_KEYWORDS, focusAutoQuiet: true, enableQuickReply: true,
        };
        this._focusQuietContext = {};
        this._history = [];
        this._snoozed = new Map();

        this._traySignals = [];
        this._sourceSignals = new Map(); // Source -> { addId, remId, destroyId, policyId }
        this._items = new Map();         // notifId -> record
        this._nextId = 1;
        this._freshTimerId = 0;
        this._bannerGuard = null;
        this._savedBannerBlocked = false;
        this._hasSavedBannerBlocked = false;
    }

    _applyBannerSuppression(tray) {
        if (!tray)
            return;
        const suppress = this._running && this._suppressBanner;
        if (suppress) {
            if (!this._bannerGuard)
                this._bannerGuard = installBannerGuard(tray, () => this._running && this._suppressBanner);
            if (this._bannerGuard) {
                syncBannerSuppression(this._bannerGuard, true);
            } else if ('bannerBlocked' in tray) {
                if (!this._hasSavedBannerBlocked) {
                    this._savedBannerBlocked = Boolean(tray._bannerBlocked);
                    this._hasSavedBannerBlocked = true;
                }
                tray.bannerBlocked = true;
            }
        } else {
            if (this._bannerGuard) {
                syncBannerSuppression(this._bannerGuard, false);
                this._bannerGuard = null;
            } else if (this._hasSavedBannerBlocked && 'bannerBlocked' in tray) {
                tray.bannerBlocked = this._savedBannerBlocked;
            }
            this._hasSavedBannerBlocked = false;
        }
    }

    start({suppressBanner = true} = {}) {
        this._suppressBanner = Boolean(suppressBanner);
        if (this._running)
            return;
        this._running = true;

        const tray = Main.messageTray;
        if (!tray)
            return;

        this._applyBannerSuppression(tray);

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
        if (this._running && tray)
            this._applyBannerSuppression(tray);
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

    setFeatureOptions({otpCopy, groupByApp, enableHistory, keywords, focusAutoQuiet, enableQuickReply} = {}) {
        const next = {...this._features};
        for (const [key, value] of Object.entries({otpCopy, groupByApp, enableHistory, focusAutoQuiet, enableQuickReply})) {
            if (typeof value === 'boolean')
                next[key] = value;
        }
        if (Array.isArray(keywords))
            next.keywords = keywords.filter(keyword => typeof keyword === 'string');
        if (JSON.stringify(next) === JSON.stringify(this._features))
            return;
        this._features = next;
        if (!next.enableHistory)
            this._history = [];
        this._emit();
    }

    setFocusQuietContext({hasFullscreen = false, activeMeetingApp = ''} = {}) {
        this._focusQuietContext = {hasFullscreen, activeMeetingApp};
    }

    isFocusQuietActive() {
        const {hasFullscreen, activeMeetingApp} = this._focusQuietContext;
        return this._features.focusAutoQuiet && (Boolean(hasFullscreen) || isMeetingContext(activeMeetingApp));
    }

    _isKeywordBreakthrough(rec) {
        return matchesBreakthroughKeyword(rec.title, rec.body, this._features.keywords);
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
        if (rule === 'pinned' || this._isKeywordBreakthrough(rec))
            return true;
        const notif = rec.notification;
        const Urgency = MessageTray.Urgency;
        const critical = Urgency && notif?.urgency === Urgency.CRITICAL;
        if (this.isFocusQuietActive() && !critical)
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
        for (const [id, {rec}] of this._snoozed) {
            if (rec.source === source)
                this._takeSnoozed(id);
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
        for (const {rec} of this._snoozed.values()) {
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
        const rec = {
            id,
            source,
            notification,
            ...initial,
            timestamp: now,
            freshUntilMs: 0,
            bannerShown: false,
            bannerAtMs: 0,
            sigIds: [],
        };
        const eligible = !isExisting && this._isBannerEligible(rec, initialRule);
        if (eligible)
            rec.freshUntilMs = now + (initialRule === 'pinned' ? PINNED_FRESH_MS : FRESH_MS);

        const syncFromNotification = () => {
            if (!this._items.has(id) && !this._snoozed.has(id))
                return;
            const prevTitle = rec.title;
            const prevBody = rec.body;
            const next = readNotif();
            Object.assign(rec, next);
            if (!this._items.has(id))
                return;
            const contentChanged = (next.title !== prevTitle || next.body !== prevBody) &&
                Boolean(next.title || next.body);
            if (contentChanged) {
                const rule = this._ruleForRecord(rec);
                const nowMs = Date.now();
                if (this._isBannerEligible(rec, rule) && (nowMs - (rec.bannerAtMs || 0)) > 400) {
                    rec.timestamp = nowMs;
                    rec.freshUntilMs = nowMs + (rule === 'pinned' ? PINNED_FRESH_MS : FRESH_MS);
                    rec.bannerShown = true;
                    rec.bannerAtMs = nowMs;
                    this._rescheduleFreshTimer();
                    this._emit();
                    this._onIncomingNotification?.(id);
                    return;
                }
            }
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
        if (eligible) {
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
            Object.assign(rec, {
                title: (notification.title || rec.source?.title || '通知').trim(),
                body: (notification.body || '').replace(/\s+/g, ' ').trim(),
            });
            const rule = this._ruleForRecord(rec);
            if (!this._isBannerEligible(rec, rule))
                return;
            const now = Date.now();
            if (rec.bannerShown && now - rec.bannerAtMs < 1000)
                return;
            const winMs = rule === 'pinned' ? PINNED_FRESH_MS : FRESH_MS;
            rec.freshUntilMs = now + winMs;
            this._rescheduleFreshTimer();
            this._emit();
            if (!rec.bannerShown || (now - (rec.bannerAtMs || 0) > 250)) {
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
        for (const [id, {rec}] of this._snoozed) {
            if (rec.notification === notification)
                this._takeSnoozed(id);
        }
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
            this._onChanged?.();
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
            const otpCode = extractOtpCode(rec.title, rec.body);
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
                isCritical: rec.notification?.urgency === MessageTray.Urgency.CRITICAL,
                otpCode: this._features.otpCopy ? otpCode : '',
                isOtp: Boolean(otpCode),
                isRestored: Boolean(rec.dismissedAtMs),
                isKeywordBreakthrough: this._isKeywordBreakthrough(rec),
                supportsReply: false,
                playing: false,
                isFresh,
                positionMs: 0,
                durationMs: 0,
                updatedAtMs: rec.timestamp,
                priority: isPinned ? (isFresh ? 95 : 45) : (isFresh ? 90 : 30),
                notifActions: rec.actions.map(a => ({id: a.id, label: a.label})),
            });
        }
        return groupNotificationsByApp(out, this._features.groupByApp);
    }

    _activationDesktopId(rec) {
        // Source application comes from GNOME's notification service. Policy
        // IDs/display names alone may not identify a real desktop application.
        const id=rec.source?.app?.get_id?.() || rec.source?._app?.get_id?.();
        if(typeof id==='string' && id.endsWith('.desktop'))return id;
        // GNOME's source policy may be the only exposed ID for a normal
        // Freedesktop notification. Require an exact installed Shell app ID;
        // this is passive animation only, never a request to raise it.
        const policy=rec.source?.policy?.id;
        if(typeof policy!=='string'||!/^[A-Za-z0-9_.-]{1,255}$/.test(policy))return '';
        const candidate=policy.endsWith('.desktop')?policy:policy+'.desktop';
        try {return Shell.AppSystem.get_default().lookup_app(candidate)?.get_id()===candidate?candidate:'';}catch{return '';}
    }

    activate(notifId,origin=null) {
        const rec=this._items.get(notifId);
        if(!rec)return false;
        this._onBeforeActivate?.(this._activationDesktopId(rec),origin);
        try {
            if(typeof rec.notification?.activate==='function') {
                rec.notification.activate();
                return true; // retain the notification's own deep link; never launch again
            }
        } catch(_e) {
            // A failed action is not a license to launch a different window.
            return false;
        }
        return false;
    }

    invokeAction(notifId,actionIdx,origin=null) {
        const rec=this._items.get(notifId);
        if(!rec)return false;
        const entry=rec.actions?.[Number(actionIdx)];
        if(entry?.action&&(!rec.notification?.actions||rec.notification.actions.includes(entry.action))) {
            this._onBeforeActivate?.(this._activationDesktopId(rec),origin);
            try {entry.action.activate();return true;} catch(_e) {}
        }
        return false;
    }

    dismiss(notifId) {
        this.dismissGroup([notifId]);
    }

    clearAll() {
        this.dismissGroup([...this._items.values()]
            .filter(rec => this._ruleForRecord(rec) !== 'muted')
            .map(rec => rec.id));
    }

    dismissGroup(ids) {
        const records = [];
        for (const id of ids) {
            const rec = this._items.get(id) ?? this._takeSnoozed(id);
            if (!rec)
                continue;
            this._items.delete(id);
            this._cleanupRecord(rec);
            if (this._features.enableHistory)
                this._rememberDismissed(rec);
            records.push(rec);
        }
        if (records.length === 0)
            return;
        this._rescheduleFreshTimer();
        for (const rec of records) {
            try {
                rec.notification?.destroy(MessageTray.NotificationDestroyedReason.DISMISSED);
            } catch (_e) {
                // ignore
            }
        }
        this._emit();
    }

    _rememberDismissed(rec) {
        const code = extractOtpCode(rec.title, rec.body);
        const sanitize = (value, limit) => String(value ?? '')
            .replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, limit);
        const message = value => code ? String(value ?? '').replace(/[0-9]{4,8}/g, '••••') : value;
        this._history.unshift({
            id: rec.id,
            title: sanitize(message(rec.title), 256),
            body: sanitize(message(rec.body), 1024),
            appName: sanitize(rec.appName, 128),
            desktopEntry: sanitize(rec.desktopEntry, 256),
            iconName: sanitize(rec.iconName, 128),
            dismissedAtMs: Date.now(),
        });
        if (this._history.length > MAX_HISTORY)
            this._history.pop();
    }

    getRecentDismissed() {
        return this._history.map(snapshot => ({...snapshot}));
    }

    restoreDismissed(histId) {
        const index = this._history.findIndex(snapshot => snapshot.id === histId);
        if (!this._running || index < 0)
            return false;
        const [snapshot] = this._history.splice(index, 1);
        this._items.set(snapshot.id, {
            ...snapshot, timestamp: Date.now(), freshUntilMs: 0, actions: [], sigIds: [],
        });
        this._emit();
        return true;
    }

    _takeSnoozed(id) {
        const entry = this._snoozed.get(id);
        if (!entry)
            return null;
        this._snoozed.delete(id);
        GLib.source_remove(entry.timerId);
        this._cleanupRecord(entry.rec);
        return entry.rec;
    }

    snooze(notifId, minutes = 15) {
        const rec = this._items.get(notifId);
        const seconds = Math.ceil(minutes * 60);
        if (!this._running || !rec || !Number.isFinite(seconds) || seconds <= 0 || seconds > 0xffffffff)
            return false;

        this._items.delete(notifId);
        const timerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._snoozed.delete(notifId);
            if (!this._running) {
                this._cleanupRecord(rec);
                return GLib.SOURCE_REMOVE;
            }
            const now = Date.now();
            const rule = this._ruleForRecord(rec);
            const eligible = this._isBannerEligible(rec, rule);
            rec.timestamp = now;
            rec.freshUntilMs = eligible ? now + (rule === 'pinned' ? PINNED_FRESH_MS : FRESH_MS) : 0;
            rec.bannerShown = eligible;
            rec.bannerAtMs = eligible ? now : 0;
            this._items.set(notifId, rec);
            this._rescheduleFreshTimer();
            this._emit();
            if (eligible)
                this._onIncomingNotification?.(notifId);
            return GLib.SOURCE_REMOVE;
        });
        this._snoozed.set(notifId, {rec, timerId});
        this._rescheduleFreshTimer();
        this._emit();
        return true;
    }

    destroy() {
        this._running = false;
        for (const id of this._snoozed.keys())
            this._takeSnoozed(id);
        this._history = [];
        this._focusQuietContext = {};
        if (this._freshTimerId) {
            GLib.source_remove(this._freshTimerId);
            this._freshTimerId = 0;
        }
        const tray = Main.messageTray;
        if (tray) {
            for (const sid of this._traySignals)
                tray.disconnect(sid);
            this._applyBannerSuppression(tray);
        } else if (this._bannerGuard) {
            uninstallBannerGuard(this._bannerGuard);
            this._bannerGuard = null;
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
