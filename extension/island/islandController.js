import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {TransferProvider} from './providers/transfer.js';
import {AppCatalog} from './appCatalog.js';
import {RenderQueue} from './renderQueue.js';
import {resolveBridgeInterval} from './bridge/scheduler.js';
import {privacyObservation} from './bridge/preferences.js';
import {ClockRelocator} from './clockRelocator.js';
import {
    evaluateQuickCalc,
    mergeActivities,
    normalizeAppRuleKey,
    selectPrimaryActivity,
    agentPillPresentation,
    idlePillActivity, shouldRelocateClock,
} from './islandLogic.js';
import {IslandView} from './islandView.js';
import {AppActivation} from './appActivation.js';
import {directActionId} from './activationLogic.js';
import {DbusActivityProvider} from './providers/dbusActivityProvider.js';
import {HardwareProvider} from './providers/hardwareProvider.js';
import {MprisProvider} from './providers/mprisProvider.js';
import {NotificationProvider} from './providers/notificationProvider.js';
import {SystemOsdProvider} from './providers/systemOsdProvider.js';
import {WorkflowProvider} from './providers/workflowProvider.js';

function rgbToHexHsl(r, g, b) {
    const ri = Math.max(0, Math.min(255, Math.round(r * 255)));
    const gi = Math.max(0, Math.min(255, Math.round(g * 255)));
    const bi = Math.max(0, Math.min(255, Math.round(b * 255)));
    const hex = `#${[ri, gi, bi].map(v => v.toString(16).padStart(2, '0').toUpperCase()).join('')}`;
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    const l = (max + min) / 2;
    let h = 0;
    let s = 0;
    if (max !== min) {
        const d = max - min;
        s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
        if (max === r)
            h = (g - b) / d + (g < b ? 6 : 0);
        else if (max === g)
            h = (b - r) / d + 2;
        else
            h = (r - g) / d + 4;
        h /= 6;
    }
    return {
        hex,
        rgb: `rgb(${ri}, ${gi}, ${bi})`,
        hsl: `hsl(${Math.round(h * 360)}, ${Math.round(s * 100)}%, ${Math.round(l * 100)}%)`,
    };
}

export class IslandController {
    constructor({settings = null, extensionPath = '', onStatsChanged} = {}) {
        this._settings = settings;
        this._extensionPath = extensionPath;
        this._onStatsChanged = onStatsChanged;
        this._config = null;
        this._effectiveMode = 'touch-only';
        this._preferredId = null;
        this._activities = [];
        this._current = null;
        this._suppressNonCriticalToast = false;
        this._privacyState = {micActive: false, cameraActive: false, screenShareActive: false};

        // Tool states (zero idle timers)
        this._destroyed = false;
        this._bridgeRuntime = null;
        this._bridgeImport = null;
        this._bridgeEpoch = 0;
        this._bridgeFailed = false;
        this._pomodoro = null; // { title, startedAtMs, durationMs, endMs, timerId }
        this._caffeineCookie = 0;
        this._caffeineWant = false;
        this._caffeineSeq = 0;
        this._colorResult = null;
        this._colorSeq = 0;
        this._colorCancellable = null;
        this._scratchDir = GLib.build_filenamev([GLib.get_user_data_dir(), 'liquid-shell']);
        this._scratchPath = GLib.build_filenamev([this._scratchDir, 'scratchpad.md']);

        this._clock = new ClockRelocator();
        this._catalog = new AppCatalog();
        this._appActivation = new AppActivation();
        this._renderQueue = new RenderQueue({
            schedule: callback => GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
                callback();
                return GLib.SOURCE_REMOVE;
            }),
            cancel: id => GLib.source_remove(id),
            render: pending => this._renderPending(pending),
        });
        this._transfers = new TransferProvider(() => this._scheduleRender(),
            act => this._onProviderToast(act), () => Boolean(Main.sessionMode?.isLocked));
        this._mpris = new MprisProvider(() => this._scheduleRender());
        this._dbus = new DbusActivityProvider({
            onChanged: () => this._scheduleRender(),
            onToastActivity: act => this._onProviderToast(act),
        });
        this._notifications = new NotificationProvider({
            onChanged: () => this._scheduleRender(),
            onIncomingNotification: notifId => this._scheduleRender(notifId),
            onBeforeActivate: (desktopId, origin) => this._appActivation.observe(desktopId,origin),
        });
        this._osd = new SystemOsdProvider({
            onOsdEvent: ev => this._view?.showOsd(ev),
        });
        this._hardware = new HardwareProvider({
            onChanged: () => this._scheduleRender(),
            onToastActivity: act => this._onProviderToast(act),
            onPrivacyChanged: state => {
                this._privacyState = state || {micActive: false, cameraActive: false, screenShareActive: false};
                this._bridgeRuntime?.setSharing(this._privacyState.screenShareActive);
                this._view?.setPrivacyState(this._config?.islandEnablePrivacy===false?null:this._privacyState);
                this._syncDownloadEvidence();
                this._workflow?.setSystemTaskPrivacy(this._privacyState.screenShareActive);
                if (this._bridgeRuntime || this._config?.islandSystemTasks || this._config?.islandPrivateSharing)
                    this._scheduleRender();
            },
        });
        this._workflow = new WorkflowProvider({
            onChanged: () => this._scheduleRender(),
            onToastActivity: act => this._onProviderToast(act),
            onScreenshotCaptured: () => {},
        });

        try {
            const colorSchema = Gio.SettingsSchemaSource.get_default()?.lookup(
                'org.gnome.settings-daemon.plugins.color', true);
            this._colorSettings = colorSchema ? new Gio.Settings({settings_schema: colorSchema}) : null;
        } catch (_e) {
            this._colorSettings = null;
        }

        this._view = new IslandView({
            onPinActivity: act => {
                this._preferredId = this._preferredId === act.id ? null : act.id;
                this._recompute(true);
            },
            onTogglePlay: (busName,owner) => this._togglePlay(busName,owner),
            onNext: (busName,owner) => this._nextTrack(busName,owner),
            onPrevious: (busName,owner) => this._prevTrack(busName,owner),
            onRaiseApp: (act,origin) => this._raiseApp(act,origin),
            onSeek: (targetMs,busName,owner,track) => this._seekTo(targetMs,busName,owner,track),
            onExpandRefresh: () => this._refreshAllMediaPositions(),
            onActivateNotification: (notifId,origin) => this._notifications.activate(notifId,origin),
            onInvokeNotifAction: (notifId, idx, origin) => this._notifications.invokeAction(notifId,idx,origin),
            onInvokeDbusAction: (act, actionId, origin) => this._invokeActivityAction(act, actionId, origin),
            onDismissActivity: act => this._dismissActivity(act),
            onClearAllNotifications: () => this._notifications.clearAll(),
            onCopyOtp: code => this._copyText(code),
            onSnoozeNotification: (notifId, mins) => this._notifications.snooze(notifId, mins),
            onQuickPinApp: act => this._toggleAppRule(act, 'pinned'),
            onQuickMuteApp: act => this._toggleAppRule(act, 'muted'),
            onSubmitReply: (act, text) => this._submitReply(act, text),
            onPillWheel: deltaDir => this._handlePillWheel(deltaDir),
            onViewModeChanged: () => this._onStatsChanged?.(this.getStats()),
            // Quick tools data & actions
            toolHandlers: {
                getToolState: () => this._buildToolState(),
                startPomodoro: (mins,rest) => this._startPomodoro(mins,rest),
                cancelPomodoro: () => this._cancelPomodoro(),
                evalCalc: expr => evaluateQuickCalc(expr),
                copyText: text => this._copyText(text),
                readScratchpad: () => this._readScratchpad(),
                saveScratchpad: text => this._saveScratchpad(text),
                toggleCaffeine: () => this._toggleCaffeine(),
                toggleNightLight: () => this._toggleNightLight(),
                pickColor: () => this._pickScreenColor(),
                getAudioState: () => this._hardware.getAudioState(),
                setOutputSink: id => this._hardware.setOutputSink(id),
                setStreamVolume: (id, frac) => this._hardware.setStreamVolume(id, frac),
                toggleStreamMute: id => this._hardware.toggleStreamMute(id),
                toggleMicMute: () => this._hardware.toggleMicMute(),
                getPowerState: () => this._hardware.getPowerState(),
                setPowerProfile: p => this._hardware.setPowerProfile(p),
                setChargeLimit80: en => this._hardware.setChargeLimit80(en),
                getDevices: () => this._hardware.getConnectedDevices(),
                refreshWeather: () => this._workflow.refreshWeather(),
                getRecentDismissed: () => this._notifications.getRecentDismissed(),
                restoreDismissed: id => this._notifications.restoreDismissed(id),
                openPath: p => this._openPath(p),
            },
        });
    }

    getStats() {
        return {
            active: Boolean(this._config?.islandEnabled && this._current),
            count: this._activities.length,
            clockRelocated: this._clock.isRelocated,
            currentTitle: '',
            sourceLabel: '',
            mprisEnabled: Boolean(this._config?.islandEnabled && this._config?.islandEnableMpris),
            dbusApiEnabled: Boolean(this._config?.islandEnabled && this._config?.islandEnableDbusApi),
            notificationsEnabled: Boolean(
                this._config?.islandEnabled && this._config?.islandEnableNotifications !== false,
            ),
            unreadNotifications: this._notifications.getUnreadCount(),
            catalogApps: this._catalog.size,
            pinnedRuleCount: (this._config?.islandNotifPinnedApps || []).length,
            mutedRuleCount: (this._config?.islandNotifMutedApps || []).length,
            viewMode: this._view.mode,
            visibleCards: this._view.visibleCardCount,
            caffeineActive: this._caffeineCookie !== 0,
            pomodoroActive: Boolean(this._pomodoro),
            privacy: this._privacyState,
        };
    }

    setFocusContext({hasFullscreen = false, activeMeetingApp = '', suppressNonCriticalToast = false} = {}) {
        this._suppressNonCriticalToast = Boolean(suppressNonCriticalToast);
        this._notifications.setFocusQuietContext({hasFullscreen, activeMeetingApp});
    }

    handlePanelDoubleClick() {
        const action = this._config?.panelDoubleClickAction || 'none';
        if (action === 'lock') {
            this._runSubprocess(['loginctl', 'lock-session']);
        } else if (action === 'toggle-desktop') {
            try {
                const ws = global.workspace_manager?.get_active_workspace?.();
                const wins = ws?.list_windows?.() ?? [];
                const anyVisible = wins.some(w => !w.minimized && !w.skip_taskbar);
                for (const w of wins) {
                    if (w.skip_taskbar)
                        continue;
                    if (anyVisible)
                        w.minimize();
                    else
                        w.unminimize();
                }
            } catch (_e) {
                // ignore
            }
        } else if (action === 'toggle-island') {
            this._view.toggleExpanded();
        }
    }

    agentRuntime(command, argument='') {
        if(!this._config?.islandEnabled||!this._config?.islandEnableDbusApi)
            return {ok:false,error:{code:'DISABLED',message:'Island or D-Bus API disabled'}};
        if(command==='weather-get')return {ok:true,weather:this._workflow.getWeatherSummary()};
        if(command==='weather-refresh'){
            if(!this._config.islandEnableWeather&&this._config.islandIdleStyle!=='weather')
                return {ok:false,error:{code:'DISABLED',message:'Weather is disabled'}};
            this._workflow.refreshWeather();
            return {ok:true,accepted:true};
        }
        if(Main.sessionMode?.isLocked||Main.overview?.visible)
            return {ok:false,error:{code:'UNAVAILABLE',message:'Desktop locked or overview visible'}};
        if(command==='expand')this._view.expand(true,false,true);
        else if(command==='collapse')this._view.collapse(false);
        else if(command==='tool-open'){
            const enabled={
                weather:Boolean(this._config.islandEnableWeather)||this._config.islandIdleStyle==='weather',
                calc:this._config.islandEnableQuickTools!==false,
                scratch:this._config.islandEnableQuickTools!==false,
                pomodoro:this._config.islandEnableQuickTools!==false,
                sysmon:false,
                mixer:this._config.islandEnableAudioMixer!==false||this._config.islandEnablePowerEvents!==false,
            };
            if(enabled[argument]!==true)return {ok:false,error:{code:'DISABLED',message:'Tool unavailable or disabled'}};
            this._view.openQuickTool(argument,true);
        }else return {ok:false,error:{code:'INVALID',message:'Unknown command'}};
        return {ok:true,viewMode:this._view.mode};
    }

    triggerQuickTool(toolName) {
        if (!this._config?.islandEnabled)
            return false;
        this._view.openQuickTool(String(toolName || 'calc'));
        return true;
    }

    _stopBridge() {
        this._bridgeEpoch++;
        this._dbus.setBridge(null);
        this._bridgeRuntime?.destroy();
        this._bridgeRuntime=null;
        this._workflow?.setDownloadEvidence(false);
        this._bridgeImport=null;
        this._bridgeFailed=false;
    }

    _syncBridge(config, powerState) {
        this._bridgePowerContext={power:powerState,mode:this._effectiveMode,lowBattery:config?.lowBatteryThreshold};
        if (!config?.islandEnabled || !config.islandEnableDbusApi || !config.bridge?.enabled || !config.bridge.adapters?.length) {
            if (this._bridgeRuntime || this._bridgeImport || this._bridgeFailed) this._stopBridge();
            return;
        }
        if (this._bridgeRuntime) { this._bridgeRuntime.configure(config.bridge,this._bridgePowerContext); return; }
        if (this._bridgeImport || this._bridgeFailed) return;
        const epoch=++this._bridgeEpoch;
        this._bridgeImport=import('./bridge/runtime.js').then(({BridgeRuntime})=>{
            if(this._destroyed||epoch!==this._bridgeEpoch||!this._config?.islandEnableDbusApi||!this._config?.bridge?.enabled||!this._config.bridge.adapters?.length)return;
            const runtime=new BridgeRuntime(()=>this._scheduleRender(), {provider:this._dbus,extensionPath:this._extensionPath});
            this._bridgeRuntime=runtime;
            runtime.setSharing(this._privacyState.screenShareActive);
            runtime.configure(this._config.bridge,this._bridgePowerContext);
        }).catch(()=>{
            if(epoch===this._bridgeEpoch){this._dbus.setBridge(null);this._bridgeRuntime?.destroy();this._bridgeRuntime=null;this._bridgeFailed=true;}
        }).finally(()=>{if(epoch===this._bridgeEpoch)this._bridgeImport=null;});
    }

    update(config, effectiveMode, powerState={}) {
        this._config = config;
        this._effectiveMode = effectiveMode || 'touch-only';
        this._appActivation.configure(config,this._effectiveMode);
        this._syncBridge(config,powerState);

        if (!config?.islandEnabled) {
            this._transfers.destroy();
            this._cancelRender();
            this._mpris.destroy();
            this._appActivation.destroy();
            this._dbus.destroy();
            this._notifications.destroy();
            this._osd.destroy();
            this._hardware.destroy();
            this._workflow.destroy();
            this._catalog.destroy();
            this._cancelPomodoro(false);
            this._releaseCaffeine();
            this._preferredId = null;
            this._activities = [];
            this._current = null;
            this._clock.sync(false);
            this._view.render({
                config,
                effectiveMode: this._effectiveMode,
                activity: null,
                activities: [],
                unreadNotifCount: 0,
                isClockRelocated: false,
            });
            return;
        }

        this._transfers.start(this._extensionPath);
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
            this._notifications.setFeatureOptions({
                otpCopy: config.islandNotifOtpCopy !== false,
                groupByApp: config.islandNotifGroupByApp !== false,
                enableHistory: config.islandNotifHistory !== false,
                keywords: config.islandNotifKeywords,
                focusAutoQuiet: config.islandNotifFocusAuto !== false,
                enableQuickReply: config.islandNotifQuickReply !== false,
            });
        } else {
            this._notifications.destroy();
        }

        if (config.islandEnableOsd !== false) {
            this._osd.start();
            this._osd.setEnabled(true);
        } else {
            this._osd.destroy();
        }

        this._hardware.configure({
            bluetooth: config.islandEnableBluetooth !== false,
            audioMixer: config.islandEnableAudioMixer !== false ||
                (config.islandPillWheelAction || 'volume') === 'volume' ||
                config.islandEnableOsd !== false,
            powerEvents: config.islandEnablePowerEvents !== false,
            usbMount: config.islandEnableUsbMount !== false,
            network: Boolean(config.islandEnableNetwork),
            privacy: privacyObservation(config),
        });

        this._workflow.setSystemTaskPrivacy(this._privacyState.screenShareActive);
        this._workflow.configure({
            downloads: config.islandEnableDownloads !== false,
            downloadEvidence: this._matchingSessionKey(),
            screenshots: config.islandEnableScreenshotCard !== false,
            gsconnect: config.islandEnableGsconnect !== false,
            calendar: Boolean(config.islandEnableCalendar),
            calendarShared: Boolean(config.bridge?.enabled&&config.islandCalendarShared),
            calendarSources: config.islandCalendarSources,
            systemTasks: Boolean(config.bridge?.enabled&&config.islandSystemTasks),
            systemTaskInterval:resolveBridgeInterval({...this._bridgePowerContext,user:config.bridge?.power}),
            weather: Boolean(config.islandEnableWeather) || config.islandIdleStyle === 'weather',
            weatherAlerts: Boolean(config.islandEnableWeather),
            weatherCity: config.islandWeatherCity || '',
            weatherSource: config.islandWeatherSource || 'auto',
            weatherIntervalMin: config.islandWeatherIntervalMin || 15,
            sysmon: false,
        });

        this._view.setPrivacyState(
            config.islandEnablePrivacy !== false
                ? this._hardware.getPrivacyState()
                : {micActive: false, cameraActive: false, screenShareActive: false},
        );

        this._recompute(false);
    }

    sendTestActivity() {
        if (this._destroyed || !this._config?.islandEnabled || !this._config.islandEnableDbusApi)
            return false;
        // Only update() owns the service lifecycle. A settings preview must
        // never export the API or add a bus subscription.
        return this._dbus.sendDemoActivity();
    }

    _localToolActivities() {
        const out = [];
        if (this._pomodoro) {
            const now = Date.now();
            const remMs = Math.max(0, this._pomodoro.endMs - now);
            out.push({
                id: 'tool:pomodoro',
                kind: 'timer',
                sourceLabel: '番茄专注',
                title: this._pomodoro.title,
                subtitle: '专注进行中',
                accentHex: '#FF6B6B',
                iconName: 'alarm-symbolic',
                countdownEndMs: this._pomodoro.endMs,
                durationMs: this._pomodoro.durationMs,
                positionMs: Math.max(0, this._pomodoro.durationMs - remMs),
                updatedAtMs: now,
                priority: 68,
                actions: [{id: 'stop-pomodoro', label: '结束'}],
                canDismiss: true,
                canSeek: false,
                canControl: false,
            });
        }
        return out;
    }

    _cancelRender() {
        this._renderQueue.cancel();
    }

    _matchingSessionKey(){
        if(Main.sessionMode?.isLocked||this._privacyState?.screenShareActive)return false;
        const ids=this._bridgeRuntime?.matchingSessions()??[];
        return ids.length?ids.sort().join(':'):false;
    }

    _syncDownloadEvidence(){this._workflow?.setDownloadEvidence(this._matchingSessionKey());}

    _scheduleRender(notifId = null) {
        this._syncDownloadEvidence();
        if (this._destroyed || !this._config?.islandEnabled)
            return;
        this._renderQueue.request(notifId);
    }

    _renderPending(pending) {
        if (this._destroyed || !this._config?.islandEnabled)
            return;
        this._recompute(true);
        if (!pending.length)
            return;
        const ids = new Set(pending);
        const cards = this._activities.filter(a => ids.has(a.id) ||
            a.groupedIds?.some(id => ids.has(id)));
        for (const card of cards.slice(0, 3).reverse())
            this._onIncomingNotification(card.id);
    }

    _recompute(notifyStats) {
        if (!this._config?.islandEnabled)
            return;

        const mprisList = this._config.islandEnableMpris ? this._mpris.getActivities() : [];
        const dbusList = this._config.islandEnableDbusApi ? this._dbus.getActivities() : [];
        const notifList = this._config.islandEnableNotifications !== false
            ? this._notifications.getActivities()
            : [];
        const privateMode = this._config.islandPrivateNotifications ||
            (this._config.islandPrivateSharing && this._privacyState?.screenShareActive);
        if (privateMode) {
            for (const n of notifList) {
                n.title = '新通知';
                n.body = n.otpCode = '';
                n.notifActions = [];
            }
        }
        this._syncDownloadEvidence();
        const bridge=this._bridgeRuntime?.reconcile(this._workflow.downloadEvidence(),{locked:Main.sessionMode?.isLocked,sharing:Boolean(this._privacyState?.screenShareActive)})??{cards:[],hidden:new Set()};
        this._bridgeHidden=bridge.hidden;
        const extraList = [
            ...this._transfers.cards(privateMode),
            ...bridge.cards,
            ...this._hardware.getActivities(),
            ...this._workflow.getActivities().filter(a=>!bridge.hidden.has(a.id)),
            ...this._localToolActivities(),
        ];
        const merged = mergeActivities(mprisList, dbusList, notifList, extraList);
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
        const {current, list} = selectPrimaryActivity(merged, this._preferredId);

        this._activities = list;
        this._current = current;
        if (!current || current.id !== this._preferredId)
            this._preferredId = null;

        const idle = current ? null : idlePillActivity(this._config, this._workflow.getWeatherSummary());
        const relocate = shouldRelocateClock(this._config, Boolean(current || idle));
        if (relocate)
            this._clock.sync(true);

        this._view.render({
            config: privateMode ? {...this._config, islandPrivateNotifications:true} : this._config,
            effectiveMode: this._effectiveMode,
            activity: current,
            pillPresentation: this._preferredId && current
                ? {...current,title:'◆ '+current.title}
                : agentPillPresentation(current, list, this._preferredId),
            idleActivity: idle,
            activities: list,
            unreadNotifCount: this._notifications.getUnreadCount(),
            isClockRelocated: relocate,
        });

        if (!relocate)
            this._clock.sync(false);

        if (notifyStats)
            this._onStatsChanged?.(this.getStats());
    }

    _onIncomingNotification(notifId) {
        if (!this._config?.islandEnabled || !notifId)
            return;
        const act = this._activities.find(
            a => a.id === notifId || (Array.isArray(a.groupedIds) && a.groupedIds.includes(notifId)),
        );
        if (!act)
            return;
        if (this._suppressNonCriticalToast && !act.isPinned && !act.isCritical && !act.isKeywordBreakthrough)
            return;
        this._view.showNotificationToast(act);
    }

    _onProviderToast(act) {
        if (this._destroyed || !this._config?.islandEnabled || !act)
            return;
        // Urgent banners need the current merged catalog and arbitration.
        // Drain the existing idle request instead of rendering twice.
        this._renderQueue.flush();
        if(this._bridgeRuntime&&this._bridgeHidden?.has(act.id))return;
        if (this._suppressNonCriticalToast && !act.isPinned)
            return;
        const match = this._activities.find(a => a.id === act.id) || act;
        this._view.showNotificationToast(match);
    }

    _refreshAllMediaPositions() {
        for (const act of this._activities) {
            if (act.kind === 'mpris' && act.busName)
                this._mpris.refreshPosition(act.busName);
        }
    }

    _invokeActivityAction(act, actionId, origin = null) {
        if (!act || !actionId)
            return;
        if (act.id?.startsWith('transfer:')) {
            this._transfers.respond(act.id.slice(9), actionId);
            return;
        }
        if (act.id?.startsWith('usb:')) {
            if (actionId === 'open')
                this._hardware.openMount(act.id);
            else if (actionId === 'eject')
                this._hardware.ejectMount(act.id);
            return;
        }
        if (act.id?.startsWith('power:')) {
            if (actionId === 'power-saver')
                this._hardware.setPowerProfile('power-saver');
            return;
        }
        if (act.id?.startsWith('dl:')) {
            if (actionId === 'open-file' && act.filePath)
                this._openPath(act.filePath);
            else if (actionId === 'open-folder' && act.folderPath)
                this._openPath(act.folderPath);
            return;
        }
        if (act.id?.startsWith('shot:')) {
            if (actionId === 'copy-shot' && act.coverPath)
                this._copyImageFile(act.coverPath);
            else if (actionId === 'pin-shot' && act.coverPath) {
                this._view.showPinnedScreenshot(act.coverPath);
                this._view.collapse(false);
            } else if (actionId === 'open-shot-dir' && act.coverPath) {
                this._openPath(GLib.path_get_dirname(act.coverPath));
            }
            return;
        }
        if (act.id === 'tool:pomodoro' && actionId === 'stop-pomodoro') {
            this._cancelPomodoro(true);
            return;
        }
        if (act.id === 'tool:color' && actionId.startsWith('copy:')) {
            this._copyText(actionId.slice(5));
            return;
        }
        if (act.id === 'privacy:active' && actionId === 'mute-mic') {
            this._hardware.toggleMicMute();
            return;
        }
        const actionAppId = act.dbusAppId || act.appId;
        if (directActionId(act)===actionId) {
            const req = this._dbus.getDirectActivation(actionAppId, actionId);
            if (req) {
                this._appActivation.begin(req, origin, global.get_current_time());
                if (this._dbus.emitDirectActivation(actionAppId, actionId)) return true;
                this._appActivation.cancel();
            }
        }
        return this._dbus.emitAction(actionAppId, actionId, act.agentGeneration);
    }

    _dismissActivity(act) {
        if (!act)
            return;
        if (act.kind === 'notification') {
            if (Array.isArray(act.groupedIds) && act.groupedIds.length > 1)
                this._notifications.dismissGroup(act.groupedIds);
            else
                this._notifications.dismiss(act.notifId || act.id);
            return;
        }
        if (act.id === 'tool:pomodoro') {
            this._cancelPomodoro(true);
            return;
        }
        if(act.agentGeneration){
            // An old actor must not dismiss a newly created activity of the same ID.
            const current=this._dbus.getActivities().find(x=>x.appId===act.appId);
            if(current?.agentGeneration!==act.agentGeneration)return;
        }
        if (act.appId)
            this._dbus.dismissActivity(act.appId, 'user');
    }

    _toggleAppRule(act, targetRule) {
        if (!this._settings || !act)
            return;
        const candidate = act.desktopEntry || act.appId || act.sourceLabel || '';
        const key = normalizeAppRuleKey(candidate.replace(/^置顶\s*·\s*/, ''));
        if (!key)
            return;
        const pinned = this._settings.get_strv('island-notif-pinned-apps')
            .map(normalizeAppRuleKey).filter(Boolean);
        const muted = this._settings.get_strv('island-notif-muted-apps')
            .map(normalizeAppRuleKey).filter(Boolean);
        const cleanPinned = pinned.filter(x => x !== key);
        const cleanMuted = muted.filter(x => x !== key);
        if (targetRule === 'pinned') {
            if (!pinned.includes(key))
                cleanPinned.push(key);
        } else if (targetRule === 'muted') {
            if (!muted.includes(key))
                cleanMuted.push(key);
        }
        this._settings.set_strv('island-notif-pinned-apps', [...new Set(cleanPinned)]);
        this._settings.set_strv('island-notif-muted-apps', [...new Set(cleanMuted)]);
    }

    _submitReply(act, text) {
        const clean = (text || '').trim();
        if (!act || !clean)
            return;
        const appId = act.dbusAppId || (act.kind !== 'notification' ? (act.appId || act.sourceLabel) : '');
        if (appId)
            return this._dbus.emitReply(appId, clean, act.agentGeneration);
    }

    _handlePillWheel(deltaDir) {
        const mode = this._config?.islandPillWheelAction || 'volume';
        if (mode === 'none')
            return;
        if (mode === 'activity') {
            const list = this._activities;
            if (list.length < 2) return;
            const index = list.findIndex(a => a.id === this._current?.id);
            this._preferredId = list[(index + (deltaDir > 0 ? -1 : 1) + list.length) % list.length].id;
            this._recompute(true);
            return;
        }
        if (mode === 'track') {
            if (deltaDir > 0)
                this._prevTrack();
            else
                this._nextTrack();
            return;
        }
        const delta = deltaDir > 0 ? 0.05 : -0.05;
        const nextFrac = this._hardware.adjustDefaultVolume(delta);
        if (nextFrac !== null) {
            this._view.showOsd({
                kind: 'volume',
                iconName: nextFrac <= 0.001 ? 'audio-volume-muted-symbolic' : 'audio-volume-high-symbolic',
                label: '系统音量',
                level: nextFrac,
                maxLevel: 1,
            });
        }
    }

    _copyText(text) {
        if (!text)
            return;
        try {
            St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, String(text));
        } catch (_e) {
            // ignore
        }
    }

    _copyImageFile(filePath) {
        if (!filePath || !GLib.file_test(filePath, GLib.FileTest.EXISTS))
            return;
        try {
            const launcher = new Gio.SubprocessLauncher({
                flags: Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE,
            });
            launcher.set_stdin_file_path(filePath);
            launcher.spawnv(['wl-copy', '--type', 'image/png']);
        } catch (_e) {
            this._copyText(filePath);
        }
    }

    _openPath(targetPath) {
        if (!targetPath)
            return;
        try {
            const uri = targetPath.includes('://')
                ? targetPath
                : Gio.File.new_for_path(targetPath).get_uri();
            Gio.AppInfo.launch_default_for_uri_async(uri, null, null, null);
        } catch (_e) {
            // ignore
        }
    }

    _runSubprocess(argv) {
        try {
            Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE);
        } catch (_e) {
            // ignore
        }
    }

    _buildToolState() {
        let nightLight = false;
        try {
            nightLight = this._colorSettings?.get_boolean('night-light-enabled') ?? false;
        } catch (_e) {
            nightLight = false;
        }
        return {
            pomodoro: this._pomodoro ? {...this._pomodoro} : null,
            caffeineActive: this._caffeineCookie !== 0 || this._caffeineWant,
            nightLight,
            colorResult: this._colorResult,
            weather: this._workflow.getWeatherSummary(),
            tasks: this._activities.filter(a => a.agentGeneration).map(a => ({
                profile: a.agentProfile, title: a.title, progress: a.progress,
                waiting: Boolean(a.agentInteraction || a.actions?.length),
            })),
            network: this._hardware.getNetworkSummary(),
        };
    }

    _startPomodoro(mins = 25, rest = false) {
        this._cancelPomodoro(false);
        const cleanMins = Math.max(1, Math.min(120, Math.round(Number(mins) || 25)));
        const durationMs = cleanMins * 60 * 1000;
        const now = Date.now();
        const timerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, cleanMins * 60, () => {
            if (!this._pomodoro)
                return GLib.SOURCE_REMOVE;
            const title = this._pomodoro.title;
            this._pomodoro = null;
            this._recompute(true);
            this._view.showNotificationToast({
                id: `pomodoro:done:${Date.now()}`,
                kind: 'status',
                sourceLabel: '番茄专注',
                title: `${title} 已完成`,
                subtitle: rest ? '休息结束，可以继续专注' : '起来喝口水、活动一下眼睛',
                iconName: 'alarm-symbolic',
                accentHex: '#30D158',
                isPinned: true,
                actions: [],
                canDismiss: true,
            });
            return GLib.SOURCE_REMOVE;
        });
        this._pomodoro = {
            title: `${cleanMins} 分钟${rest ? "休息" : "专注"}`,
            startedAtMs: now,
            durationMs,
            endMs: now + durationMs,
            timerId,
        };
        this._recompute(true);
    }

    _cancelPomodoro(recompute = true) {
        if (this._pomodoro?.timerId) {
            try {
                GLib.source_remove(this._pomodoro.timerId);
            } catch (_e) {
                // ignore
            }
        }
        const had = Boolean(this._pomodoro);
        this._pomodoro = null;
        if (had && recompute)
            this._recompute(true);
    }

    _toggleCaffeine() {
        this._caffeineWant = !this._caffeineWant;
        const seq = ++this._caffeineSeq;
        if (!this._caffeineWant) {
            this._releaseCaffeine();
            return false;
        }
        if (this._caffeineCookie)
            return true;
        try {
            Gio.DBus.session.call(
                'org.gnome.SessionManager',
                '/org/gnome/SessionManager',
                'org.gnome.SessionManager',
                'Inhibit',
                new GLib.Variant('(susu)', ['Liquid Shell', 0, 'Keep display awake', 8]),
                new GLib.VariantType('(u)'),
                Gio.DBusCallFlags.NONE,
                1500,
                null,
                (conn, res) => {
                    let cookie = 0;
                    try {
                        [cookie] = conn.call_finish(res).deepUnpack();
                        cookie = Number(cookie) || 0;
                    } catch (_e) {
                        cookie = 0;
                    }
                    if (!cookie) {
                        if (!this._destroyed && seq === this._caffeineSeq) {
                            this._caffeineWant = false;
                            this._view?.refreshToolPanel();
                            this._onStatsChanged?.(this.getStats());
                        }
                        return;
                    }
                    if (this._destroyed || !this._caffeineWant || seq !== this._caffeineSeq) {
                        this._uninhibitCookie(cookie);
                        return;
                    }
                    this._caffeineCookie = cookie;
                    this._view?.refreshToolPanel();
                    this._onStatsChanged?.(this.getStats());
                },
            );
            return true;
        } catch (_e) {
            this._caffeineWant = false;
            return false;
        }
    }

    _uninhibitCookie(cookie) {
        if (!cookie)
            return;
        try {
            Gio.DBus.session.call(
                'org.gnome.SessionManager',
                '/org/gnome/SessionManager',
                'org.gnome.SessionManager',
                'Uninhibit',
                new GLib.Variant('(u)', [cookie]),
                null,
                Gio.DBusCallFlags.NONE,
                1000,
                null,
                null,
            );
        } catch (_e) {
            // ignore
        }
    }

    _releaseCaffeine() {
        this._caffeineWant = false;
        this._caffeineSeq++;
        const cookie = this._caffeineCookie;
        this._caffeineCookie = 0;
        if (cookie)
            this._uninhibitCookie(cookie);
        if (!this._destroyed) {
            this._view?.refreshToolPanel();
            this._onStatsChanged?.(this.getStats());
        }
    }

    _toggleNightLight() {
        if (!this._colorSettings)
            return false;
        try {
            const cur = this._colorSettings.get_boolean('night-light-enabled');
            this._colorSettings.set_boolean('night-light-enabled', !cur);
            return !cur;
        } catch (_e) {
            return false;
        }
    }

    _pickScreenColor() {
        this._view.collapse(true);
        this._colorCancellable?.cancel();
        const cancellable = new Gio.Cancellable();
        this._colorCancellable = cancellable;
        const seq = ++this._colorSeq;
        try {
            Gio.DBus.session.call(
                'org.gnome.Shell.Screenshot',
                '/org/gnome/Shell/Screenshot',
                'org.gnome.Shell.Screenshot',
                'PickColor',
                null,
                new GLib.VariantType('(a{sv})'),
                Gio.DBusCallFlags.NONE,
                30000,
                cancellable,
                (conn, res) => {
                    try {
                        const [dict] = conn.call_finish(res).deepUnpack();
                        if (this._destroyed || seq !== this._colorSeq || cancellable.is_cancelled())
                            return;
                        const rgbVariant = dict.color;
                        const [r, g, b] = rgbVariant?.deepUnpack?.() || rgbVariant || [];
                        if ([r, g, b].every(n => typeof n === 'number')) {
                            this._colorResult = rgbToHexHsl(r, g, b);
                            this._copyText(this._colorResult.hex);
                            this._view.showNotificationToast({
                                id: 'tool:color',
                                kind: 'status',
                                sourceLabel: '屏幕取色',
                                title: `${this._colorResult.hex} (已复制)`,
                                subtitle: `${this._colorResult.rgb} · ${this._colorResult.hsl}`,
                                accentHex: this._colorResult.hex,
                                iconName: 'color-select-symbolic',
                                actions: [
                                    {id: `copy:${this._colorResult.rgb}`, label: 'RGB'},
                                    {id: `copy:${this._colorResult.hsl}`, label: 'HSL'},
                                ],
                                canDismiss: true,
                            });
                        }
                    } catch (_e) {
                        // cancelled or unsupported
                    }
                },
            );
        } catch (_e) {
            // ignore
        }
    }

    _readScratchpad() {
        try {
            if (!GLib.file_test(this._scratchPath, GLib.FileTest.EXISTS))
                return '';
            const [ok, bytes] = GLib.file_get_contents(this._scratchPath);
            return ok ? new TextDecoder().decode(bytes) : null;
        } catch (_e) {
            return null;
        }
    }

    _saveScratchpad(text) {
        try {
            GLib.mkdir_with_parents(this._scratchDir, 0o755);
            GLib.file_set_contents(this._scratchPath, String(text || ''));
            return true;
        } catch (_e) {
            return false;
        }
    }

    _togglePlay(busName=null,owner=null) {
        const target=busName||this._current?.busName;
        if(target)this._mpris.playPause(target,busName?owner:this._current?.owner);
    }

    _nextTrack(busName=null,owner=null) {
        const target=busName||this._current?.busName;
        if(target)this._mpris.next(target,busName?owner:this._current?.owner);
    }

    _prevTrack(busName=null,owner=null) {
        const target=busName||this._current?.busName;
        if(target)this._mpris.previous(target,busName?owner:this._current?.owner);
    }

    _seekTo(targetMs,busName,owner,track) {
        if(busName)this._mpris.seekTo(busName,targetMs,owner,track);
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
        push(act.windowHint);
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

    _raiseApp(act = null, origin = null) {
        const target = act || this._current;
        if (!target)
            return;
        if (target.kind === 'notification') {
            this._notifications.activate(target.notifId || target.id,origin);
            return;
        }
        if (directActionId(target)) {
            this._invokeActivityAction(target,directActionId(target),origin);
            return;
        }
        const win = this._findMatchingWindow(target);
        if (win) {
            const entry=this._catalog.resolve(target);
            this._appActivation.observe(entry?.desktopId,origin);
            Main.activateWindow(win);
            return;
        }
        const entry=this._catalog.resolve(target);
        this._appActivation.observe(entry?.desktopId,origin);
        if (this._catalog.launchOrActivate(target))
            return;
        if (target.busName)
            this._mpris.raise(target.busName,target.owner);
    }

    destroy() {
        this._destroyed = true;
        this._stopBridge();
        this._cancelRender();
        this._colorSeq++;
        if (this._colorCancellable) {
            this._colorCancellable.cancel();
            this._colorCancellable = null;
        }
        this._cancelPomodoro(false);
        this._releaseCaffeine();
        this._mpris.destroy();
        this._appActivation.destroy();
        this._dbus.destroy();
        this._notifications.destroy();
        this._osd.destroy();
        this._hardware.destroy();
        this._workflow.destroy();
        this._catalog.destroy();
        this._transfers.destroy();
        this._view.destroy();
        this._clock.destroy();
        this._colorSettings = null;
        this._activities = [];
        this._current = null;
        this._preferredId = null;
    }
}
