import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

import { BmsCoordinator } from './core/bmsCoordinator.js';
import { DropHubCoordinator } from './core/dropHubCoordinator.js';
import { DynamicStyle } from './core/dynamicStyle.js';
import { PowerMonitor } from './core/powerMonitor.js';
import { SurfaceBinder } from './core/surfaceBinder.js';
import { WallpaperEngine } from './core/wallpaperEngine.js';
import { IslandController } from './island/islandController.js';
import {isBridgePrivateKey,readBridgePreferences} from './island/bridge/preferences.js';
import { resolveAutomationOverrides } from './island/islandLogic.js';
import { loadPresets, resolveEffectivePowerMode } from './shared/presets.js';

const DBUS_IFACE_XML = `
<node>
  <interface name="io.github.lbg2002.LiquidGlassStudio">
    <method name="GetRuntimeStatus">
      <arg type="s" direction="out" name="statusJson"/>
    </method>
    <method name="SendTestNotification">
      <arg type="b" direction="out" name="sent"/>
    </method>
    <method name="SendTestIsland">
      <arg type="b" direction="out" name="sent"/>
    </method>
    <method name="RestoreBmsBackup">
      <arg type="b" direction="out" name="restored"/>
    </method>
    <method name="ForceSync">
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="TriggerQuickTool">
      <arg type="s" direction="in" name="toolName"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="AgentRuntime">
      <arg type="s" direction="in" name="command"/>
      <arg type="s" direction="in" name="argument"/>
      <arg type="s" direction="out" name="resultJson"/>
    </method>
    <method name="ExportConfig">
      <arg type="s" direction="out" name="configJson"/>
    </method>
    <method name="ImportConfig">
      <arg type="s" direction="in" name="configJson"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
  </interface>
</node>`;

const SKIP_CONFIG_KEYS = new Set(['runtime-status-json', 'bms-backup-json', 'weather-favorites']);

export default class LiquidGlassStudioExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._settingsSigId = 0;
        this._syncTimerId = 0;
        this._startupCompleteSigId = 0;
        this._postStartupTimerId = 0;
        this._dbusImpl = null;
        this._dbusNameId = 0;
        this._powerState = {
            onBattery: false,
            batteryPercent: -1,
            hasBattery: false,
            powerProfile: 'balanced',
        };
        this._binderStats = {
            activeEffects: 0,
            boundActors: 0,
            dockDetected: false,
            previewDetected: false,
        };
        this._effective = {
            mode: 'touch-only',
            reason: '触碰即渲 · 闲置零渲染（默认低功耗）',
            downgraded: false,
        };

        this._bms = new BmsCoordinator(this._settings);
        this._style = new DynamicStyle();
        this._binder = new SurfaceBinder({
            onDockHoverChanged: hovered => this._bms.setDockHovered(hovered),
            onPanelDoubleClick: () => this._island?.handlePanelDoubleClick(),
            onStatsChanged: stats => {
                this._binderStats = stats;
                this._publishStatusSnapshot();
            },
        });
        this._island = new IslandController({
            settings: this._settings,
            extensionPath: this.path,
            onStatsChanged: () => this._publishStatusSnapshot(),
        });
        this._wallpaper = new WallpaperEngine({
            onAdaptiveTheme: theme => this._applyAdaptiveWallpaperTheme(theme),
            onDayNightSwitch: presetId => this._applyPresetId(presetId),
        });
        this._dropHub = new DropHubCoordinator(this.path, (edge, percent) => {
            const key = 'drop-hub-offset-' + edge;
            if (this._settings && this._settings.get_int(key) !== percent)
                this._settings.set_int(key, percent);
            if (this._settings && this._settings.get_string('drop-hub-edge') !== edge)
                this._settings.set_string('drop-hub-edge', edge);
        });
        this._powerMonitor = new PowerMonitor(state => {
            this._powerState = state;
            this._scheduleApply(30);
        });
        this._powerState = this._powerMonitor.state;
        this._displaySigs = [];
        this._suppressApplyCount = 0;
        this._interfaceSettings = null;
        this._interfaceSchemeSigId = 0;
        try {
            this._interfaceSettings = new Gio.Settings({ schema_id: 'org.gnome.desktop.interface' });
            this._interfaceSchemeSigId = this._interfaceSettings.connect('changed', (_settings, key) => {
                if (key === 'color-scheme' || key === 'enable-animations')
                    this._scheduleApply(40);
            });
        } catch (_e) {
            this._interfaceSettings = null;
        }

        this._settingsSigId = this._settings.connect('changed', (_s, key) => {
            if (SKIP_CONFIG_KEYS.has(key) || this._suppressApplyCount > 0)
                return;
            this._scheduleApply(40);
        });

        if (global.display) {
            this._displaySigs.push(
                global.display.connect('in-fullscreen-changed', () => this._syncAutomationContext()),
                global.display.connect('notify::focus-window', () => this._syncAutomationContext()),
            );
        }

        this._binder.start();
        this._applyAll();
        this._exportDbus();

        if (Main.layoutManager?._startingUp) {
            this._startupCompleteSigId = Main.layoutManager.connect('startup-complete', () => {
                if (this._startupCompleteSigId && Main.layoutManager) {
                    Main.layoutManager.disconnect(this._startupCompleteSigId);
                    this._startupCompleteSigId = 0;
                }
                this._scheduleApply(120);
                Main.panel?.queue_relayout?.();
                this._schedulePostStartupRefresh(900);
            });
        } else {
            this._schedulePostStartupRefresh(400);
        }
    }

    _schedulePostStartupRefresh(delayMs = 800) {
        if (this._postStartupTimerId) {
            GLib.source_remove(this._postStartupTimerId);
            this._postStartupTimerId = 0;
        }
        this._postStartupTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delayMs, () => {
            this._postStartupTimerId = 0;
            this._applyAll();
            Main.panel?.queue_relayout?.();
            Main.panel?.queue_redraw?.();
            return GLib.SOURCE_REMOVE;
        });
    }

    _readConfig() {
        const s = this._settings;
        return {
            enabled: s.get_boolean('enabled'),
            preset: s.get_string('preset'),
            renderMode: s.get_string('render-mode'),
            idleCooldownMs: s.get_int('idle-cooldown-ms'),
            idleDockBackdrop: s.get_string('idle-dock-backdrop'),
            touchUpgradeDockRefraction: s.get_boolean('touch-upgrade-dock-refraction'),
            popupLiveBackdrop: s.get_boolean('popup-live-backdrop'),
            dockLiveBackdropWhenAutohide: s.get_boolean('dock-live-backdrop-when-autohide'),
            applyPanelMenus: s.get_boolean('apply-panel-menus'),
            applyOverviewGlass: s.get_boolean('apply-overview-glass'),
            snellCurve: s.get_double('snell-curve'),
            refractionReach: s.get_int('refraction-reach'),
            fresnelWidth: s.get_double('fresnel-width'),
            dockGlassBoost: s.get_double('dock-glass-boost'),
            batteryAutoDowngrade: s.get_boolean('battery-auto-downgrade'),
            batteryTargetMode: s.get_string('battery-target-mode'),
            lowBatteryThreshold: s.get_int('low-battery-threshold'),
            lowBatteryMode: s.get_string('low-battery-mode'),
            respectPowerSaver: s.get_boolean('respect-power-saver'),
            syncBlurMyShell: s.get_boolean('sync-blur-my-shell'),
            applyDock: s.get_boolean('apply-dock'),
            applyDockIcons: s.get_boolean('apply-dock-icons'),
            applyDockPreview: s.get_boolean('apply-dock-preview'),
            applyNotifications: s.get_boolean('apply-notifications'),
            applyNotificationCenter: s.get_boolean('apply-notification-center'),
            applyQuickSettings: s.get_boolean('apply-quick-settings'),
            applyTopBar: s.get_boolean('apply-top-bar'),
            topBarStyle: s.get_string('top-bar-style'),
            topBarBorderless: s.settings_schema?.has_key('top-bar-borderless') ? s.get_boolean('top-bar-borderless') : false,
            topBarTouchLiquid: s.get_boolean('top-bar-touch-liquid'),
            topBarTintColor: s.get_string('top-bar-tint-color'),
            topBarOpacity: s.get_double('top-bar-opacity'),
            dockPreserveTint: s.get_boolean('dock-preserve-tint'),
            refractionStrength: s.get_double('refraction-strength'),
            blurRadius: s.get_int('blur-radius'),
            bezelWidth: s.get_int('bezel-width'),
            glassThickness: s.get_double('glass-thickness'),
            rimSpread: s.get_double('rim-spread'),
            rgbFringing: s.get_double('rgb-fringing'),
            fresnelGloss: s.get_double('fresnel-gloss'),
            fresnelAngle: s.get_int('fresnel-angle'),
            specularStrength: s.get_double('specular-strength'),
            edgeBorder: s.get_double('edge-border'),
            edgeGlow: s.get_double('edge-glow'),
            tintStrength: s.get_double('tint-strength'),
            tintColor: s.get_string('tint-color'),
            darkModeTintColor: s.get_string('dark-mode-tint-color'),
            lightModeTextColor: s.settings_schema?.has_key('light-mode-text-color')
                ? s.get_string('light-mode-text-color')
                : 'rgba(20,26,38,0.96)',
            darkModeTextColor: s.settings_schema?.has_key('dark-mode-text-color')
                ? s.get_string('dark-mode-text-color')
                : 'rgba(243,246,252,0.96)',
            adaptiveThemeTint: s.get_boolean('adaptive-theme-tint'),
            shimmerStyle: s.get_string('shimmer-style'),
            shimmerPrimaryColor: s.get_string('shimmer-primary-color'),
            shimmerSecondaryColor: s.get_string('shimmer-secondary-color'),
            shimmerIntensity: s.get_double('shimmer-intensity'),
            shimmerSweepOnTouch: s.get_boolean('shimmer-sweep-on-touch'),
            shimmerSweepDurationMs: s.get_int('shimmer-sweep-duration-ms'),
            shimmerBandWidth: s.get_double('shimmer-band-width'),
            cornerRadius: s.get_int('corner-radius'),
            frostNoise: s.get_double('frost-noise'),
            hoverSpecularFollow: s.get_boolean('hover-specular-follow'),
            hoverScale: s.get_double('hover-scale'),
            pressScale: s.get_double('press-scale'),
            pressRefractionBoost: s.get_double('press-refraction-boost'),
            springDurationMs: s.get_int('spring-duration-ms'),
            islandEnabled: s.get_boolean('island-enabled'),
            bridge: readBridgePreferences(s),
            islandActivationEnabled: s.get_boolean('island-activation-enabled'),
            islandActivationMode: s.get_string('island-activation-mode'),
            islandActivationStyle: s.get_string('island-activation-style'),
            islandActivationDurationMs: s.get_int('island-activation-duration-ms'),
            islandActivationAppRules: s.get_strv('island-activation-app-rules'),
            islandActivationStyleRules: s.settings_schema?.has_key('island-activation-style-rules')?s.get_strv('island-activation-style-rules'):[],
            islandActivationDurationRules: s.settings_schema?.has_key('island-activation-duration-rules')?s.get_strv('island-activation-duration-rules'):[],
            islandClockMode: s.get_string('island-clock-mode'),
            islandPosition: s.get_string('island-position'),
            islandEnableMpris: s.get_boolean('island-enable-mpris'),
            islandEnableDbusApi: s.get_boolean('island-enable-dbus-api'),
            islandGlassRefraction: s.get_boolean('island-glass-refraction'),
            islandCardStyle: s.get_string('island-card-style'),
            islandFollowAccent: s.get_boolean('island-follow-accent'),
            islandCompactMaxWidth: s.get_int('island-compact-max-width'),
            islandPillHeight: s.get_int('island-pill-height'),
            islandPillFontSize: s.get_int('island-pill-font-size'),
            islandLyricMarquee: s.get_boolean('island-lyric-marquee'),
            islandCardWidth: s.get_int('island-card-width'),
            islandCardHeight: s.get_int('island-card-height'),
            islandCardFontSize: s.get_int('island-card-font-size'),
            islandToastDurationSec: s.get_int('island-toast-duration-sec'),
            islandEnableNotifications: s.get_boolean('island-enable-notifications'),
            islandSuppressSystemBanner: s.get_boolean('island-suppress-system-banner'),
            islandPillGlow: s.get_boolean('island-pill-glow'),
            islandNotifPinnedApps: s.get_strv('island-notif-pinned-apps'),
            islandNotifMutedApps: s.get_strv('island-notif-muted-apps'),
            // Modular Wave 1-2 feature flags & Desktop aesthetics
            islandEnableOsd: s.get_boolean('island-enable-osd'),
            islandEnableBluetooth: s.get_boolean('island-enable-bluetooth'),
            islandEnableAudioMixer: s.get_boolean('island-enable-audio-mixer'),
            islandEnablePowerEvents: s.get_boolean('island-enable-power-events'),
            islandEnableUsbMount: s.get_boolean('island-enable-usb-mount'),
            islandEnableNetwork: s.get_boolean('island-enable-network'),
            islandEnablePrivacy: s.get_boolean('island-enable-privacy'),
            islandEnableDownloads: s.get_boolean('island-enable-downloads'),
            islandEnableDropShelf: s.get_boolean('island-enable-drop-shelf'),
            dropHubOffsets: {left: s.get_int('drop-hub-offset-left') / 100,
                right: s.get_int('drop-hub-offset-right') / 100, top: s.get_int('drop-hub-offset-top') / 100},
            dropHubWake: s.get_boolean('drop-hub-wake'),
            dropHubEdge: s.get_string('drop-hub-edge'),
            dropHubAutoRemove: s.get_boolean('drop-hub-auto-remove'),
            islandEnableScreenshotCard: s.get_boolean('island-enable-screenshot-card'),
            islandEnableLanShare: s.get_boolean('island-enable-lan-share'),
            islandNotifOtpCopy: s.get_boolean('island-notif-otp-copy'),
            islandNotifGroupByApp: s.get_boolean('island-notif-group-by-app'),
            islandNotifSnooze: s.get_boolean('island-notif-snooze'),
            islandNotifHistory: s.get_boolean('island-notif-history'),
            islandNotifKeywords: s.get_strv('island-notif-keywords'),
            islandNotifFocusAuto: s.get_boolean('island-notif-focus-auto'),
            islandNotifQuickReply: s.get_boolean('island-notif-quick-reply'),
            islandEnableQuickTools: s.get_boolean('island-enable-quick-tools'),
            islandOverlayMonitor: s.get_string('island-overlay-monitor'),
            islandPinplan: s.get_boolean('island-pinplan'),
            islandEnableCalendar: s.get_boolean('island-enable-calendar'),
            islandCalendarShared: Boolean(s.settings_schema?.has_key('island-bridge-calendar-shared')&&s.get_boolean('island-bridge-calendar-shared')),
            islandCalendarSources: s.settings_schema?.has_key('island-bridge-calendar-sources')?s.get_strv('island-bridge-calendar-sources'):[],
            islandSystemTasks: Boolean(s.settings_schema?.has_key('island-bridge-system-tasks')&&s.get_boolean('island-bridge-system-tasks')),
            islandEnableWeather: s.get_boolean('island-enable-weather'),
            islandWeatherCity: s.settings_schema?.has_key?.('island-weather-city')
                ? s.get_string('island-weather-city')
                : '',
            islandIdleStyle: s.get_string('island-idle-style') === 'fish' ? 'whale' : s.get_string('island-idle-style'),
            islandSignatureText: s.get_string('island-signature-text'),
            islandSignatureColor: s.get_string('island-signature-color'),
            islandSignatureBold: s.get_boolean('island-signature-bold'),
            islandWhalePeriodSec: s.get_int('island-whale-period-sec'),
            islandWeatherCompact: s.get_boolean('island-weather-compact'),
            islandWeatherShowCity: s.get_boolean('island-weather-show-city'),
            islandExpandTrigger: s.get_string('island-expand-trigger'),
            islandAnimationStyle: s.get_string('island-animation-style'),
            islandAnimationDurationMs: s.get_int('island-animation-duration-ms'),
            islandWeatherLeft: s.get_string('island-weather-left'),
            islandWeatherRight: s.get_string('island-weather-right'),
            islandWeatherCardMode: s.get_string('island-weather-card-mode'),
            islandWeatherSolarTint: s.get_boolean('island-weather-solar-tint'),
            islandWeatherSource: s.get_string('island-weather-source'),
            islandWeatherIntervalMin: s.get_int('island-weather-interval-min'),
            islandPillWheelAction: s.get_string('island-pill-wheel-action'),
            panelDoubleClickAction: s.get_string('panel-double-click-action'),
            topBarSmartAdaptive: s.get_boolean('top-bar-smart-adaptive'),
            applySystemOsds: s.get_boolean('apply-system-osds'),
            applyFocusBorder: s.get_boolean('apply-focus-border'),
            wallpaperAdaptiveTint: s.get_boolean('wallpaper-adaptive-tint'),
            autoDayNightPreset: s.get_boolean('auto-day-night-preset'),
            reduceMotion: s.get_boolean('reduce-motion') || this._interfaceSettings?.get_boolean('enable-animations') === false,
            islandEnableGsconnect: s.get_boolean('island-enable-gsconnect'),
            islandEnableSysmon: s.get_boolean('island-enable-sysmon'),
            islandPrivateSharing: s.get_boolean('island-private-sharing'),
            islandFocusApps: s.get_string('island-focus-apps'),
            islandPrivateNotifications: s.get_boolean('island-private-notifications'),
            islandEnableAutomation: s.get_boolean('island-enable-automation'),
        };
    }

    _readDesktopContext() {
        const mon = Main.layoutManager?.primaryMonitor ?? Main.layoutManager?.currentMonitor;
        const primaryIdx = Main.layoutManager?.primaryIndex ?? 0;
        const hasFullscreenWindow = Boolean(
            mon?.inFullscreen ||
            global.display?.get_monitor_in_fullscreen?.(primaryIdx),
        );
        const focusWin = global.display?.get_focus_window?.() ?? null;
        const activeWm = focusWin
            ? [focusWin.get_wm_class?.(), focusWin.get_gtk_application_id?.(), focusWin.get_title?.()]
                .filter(Boolean).join(' ')
            : '';
        return {
            hasFullscreenWindow,
            onBattery: Boolean(this._powerState?.onBattery),
            monitorWidth: Number(mon?.width || 1920),
            workHours: new Date().getHours() >= 9 && new Date().getHours() < 18,
            focusIds: [focusWin?.get_wm_class?.(),focusWin?.get_gtk_application_id?.()].filter(Boolean),
            activeMeetingApp: activeWm,
        };
    }

    _syncAutomationContext() {
        const raw = this._baseConfig ?? this._readConfig();
        const ctx = this._readDesktopContext();
        const auto = resolveAutomationOverrides(raw, ctx);
        if (auto.effectiveRefraction !== this._lastRefraction || auto.compactMaxWidth !== this._lastWidth)
            this._scheduleApply();
        this._island?.setFocusContext({
            hasFullscreen: ctx.hasFullscreenWindow,
            activeMeetingApp: ctx.activeMeetingApp,
            suppressNonCriticalToast: auto.suppressNonCriticalToast,
        });
    }

    _applyAdaptiveWallpaperTheme(theme) {
        if (!this._settings || !theme)
            return;
        this._suppressApplyCount++;
        try {
            if (theme.tintColor)
                this._settings.set_string('tint-color', theme.tintColor);
            if (theme.darkTintColor)
                this._settings.set_string('dark-mode-tint-color', theme.darkTintColor);
        } finally {
            this._suppressApplyCount = Math.max(0, this._suppressApplyCount - 1);
        }
        this._scheduleApply(40);
    }

    _applyPresetId(presetId) {
        if (!this._settings || !presetId)
            return;
        const presets = loadPresets();
        const match = presets.find(p => p.id === presetId) ||
            (presetId === 'cyber-night' ? presets.find(p => p.id === 'ios27-tinted') : null);
        if (!match?.values)
            return;
        this._suppressApplyCount++;
        try {
            const schema = this._settings.settings_schema;
            this._settings.set_string('preset', match.id);
            for (const [key, val] of Object.entries(match.values)) {
                if (isBridgePrivateKey(key) || !schema?.has_key(key))
                    continue;
                if (typeof val === 'boolean')
                    this._settings.set_boolean(key, val);
                else if (typeof val === 'number') {
                    const typeStr = schema.get_key(key).get_value_type().dup_string();
                    if (typeStr === 'i')
                        this._settings.set_int(key, Math.round(val));
                    else
                        this._settings.set_double(key, Number(val));
                } else if (typeof val === 'string') {
                    this._settings.set_string(key, val);
                }
            }
        } finally {
            this._suppressApplyCount = Math.max(0, this._suppressApplyCount - 1);
        }
        this._scheduleApply(40);
    }

    _scheduleApply(delayMs = 40) {
        if (this._syncTimerId)
            GLib.source_remove(this._syncTimerId);
        this._syncTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delayMs, () => {
            this._syncTimerId = 0;
            this._applyAll();
            return GLib.SOURCE_REMOVE;
        });
    }

    _applyAll() {
        const baseConfig = this._readConfig();
        const ctx = this._readDesktopContext();
        this._baseConfig = baseConfig;
        const auto = resolveAutomationOverrides(baseConfig, ctx);
        this._lastRefraction = auto.effectiveRefraction;
        this._lastWidth = auto.compactMaxWidth;
        const config = {
            ...baseConfig,
            batteryAnimation: Boolean(ctx.onBattery && baseConfig.islandEnableAutomation),
            islandCompactMaxWidth: auto.compactMaxWidth ?? baseConfig.islandCompactMaxWidth,
            islandGlassRefraction: baseConfig.islandGlassRefraction && (auto.effectiveRefraction !== false),
            islandCardStyle: auto.effectiveRefraction === false ? 'frosted-css' : baseConfig.islandCardStyle,
            suppressNonCriticalToast: Boolean(auto.suppressNonCriticalToast),
            springDurationMs: baseConfig.reduceMotion ? 0 : baseConfig.springDurationMs,
        };
        this._effective = resolveEffectivePowerMode(config, this._powerState);
        this._wallpaper?.configure({
            wallpaperAdaptiveTint: config.wallpaperAdaptiveTint,
            autoDayNightPreset: config.autoDayNightPreset,
        });
        this._style.apply(config, this._effective.mode);
        this._bms.sync(config, this._effective.mode);
        this._binder.update(config, this._effective.mode);
        this._island?.setFocusContext({
            hasFullscreen: ctx.hasFullscreenWindow,
            activeMeetingApp: ctx.activeMeetingApp,
            suppressNonCriticalToast: config.suppressNonCriticalToast,
        });
        this._island.update(config, this._effective.mode, this._powerState);
        this._dropHub?.update(config);
        this._binderStats = this._binder.getStats();
        this._publishStatusSnapshot();
    }

    _buildStatusPayload() {
        return {
            extensionActive: true,
            effectiveMode: this._effective.mode,
            reason: this._effective.reason,
            downgraded: this._effective.downgraded,
            onBattery: this._powerState.onBattery,
            hasBattery: this._powerState.hasBattery,
            batteryPercent: this._powerState.batteryPercent,
            powerProfile: this._powerState.powerProfile,
            activeEffects: this._binderStats.activeEffects,
            boundActors: this._binderStats.boundActors,
            dockDetected: this._binderStats.dockDetected,
            previewDetected: this._binderStats.previewDetected,
            bmsAvailable: this._bms.isAvailable,
            bmsSynced: this._bms.isSynced,
            island: this._island?.getStats() || {
                active: false,
                count: 0,
                clockRelocated: false,
                currentTitle: '',
                sourceLabel: '',
                mprisEnabled: false,
                dbusApiEnabled: false,
            },

        };
    }

    _publishStatusSnapshot() {
        if (!this._settings)
            return;
        const json = JSON.stringify(this._buildStatusPayload());
        if (this._settings.get_string('runtime-status-json') !== json)
            this._settings.set_string('runtime-status-json', json);
    }

    _exportDbus() {
        this._dbusImpl = Gio.DBusExportedObject.wrapJSObject(DBUS_IFACE_XML, this);
        this._dbusImpl.export(Gio.DBus.session, '/io/github/lbg2002/LiquidGlassStudio');
        this._dbusNameId = Gio.bus_own_name(
            Gio.BusType.SESSION,
            'io.github.lbg2002.LiquidGlassStudio',
            Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE,
            null,
            null,
            null
        );
    }

    GetRuntimeStatus() {
        return JSON.stringify({...this._buildStatusPayload(),updatedAt:Date.now()});
    }

    SendTestNotification() {
        const title = 'Liquid Shell · 效果测试';
        const body = '将鼠标悬停或点击此通知，即可在灵动岛或液态玻璃通知中查看交互效果（支持 D-Bus 手表转发）。';
        try {
            Gio.DBus.session.call(
                'org.freedesktop.Notifications',
                '/org/freedesktop/Notifications',
                'org.freedesktop.Notifications',
                'Notify',
                new GLib.Variant('(susssasa{sv}i)', [
                    'Liquid Shell',
                    0,
                    'preferences-system-notifications-symbolic',
                    title,
                    body,
                    [],
                    {},
                    5000,
                ]),
                null,
                Gio.DBusCallFlags.NONE,
                1500,
                null,
                (conn, res) => {
                    try {
                        conn.call_finish(res);
                    } catch (_e) {
                        Main.notify(title, body);
                    }
                },
            );
        } catch (_e) {
            Main.notify(title, body);
        }
        return true;
    }

    SendTestIsland() {
        return this._island?.sendTestActivity() ?? false;
    }

    RestoreBmsBackup() {
        const ok = this._bms.restoreBackup();
        this._publishStatusSnapshot();
        return ok;
    }

    ForceSync() {
        this._applyAll();
        return true;
    }

    TriggerQuickTool(toolName) {
        return this._island?.triggerQuickTool(toolName) ?? false;
    }

    AgentRuntime(command, argument) {
        try {
            return JSON.stringify(this._island?.agentRuntime(command,argument)||
                {ok:false,error:{code:'DISABLED',message:'Island unavailable'}});
        }catch(_error){
            return JSON.stringify({ok:false,error:{code:'FAILED',message:'Runtime command failed'}});
        }
    }

    ExportConfig() {
        if (!this._settings)
            return '{}';
        const out = {};
        const schema = this._settings.settings_schema;
        for (const key of schema.list_keys()) {
            if (!SKIP_CONFIG_KEYS.has(key) && !isBridgePrivateKey(key))
                out[key] = this._settings.get_value(key).recursiveUnpack();
        }
        return JSON.stringify(out, null, 2);
    }

    ImportConfig(configJson) {
        if (!this._settings)
            return false;
        try {
            const parsed = JSON.parse(configJson);
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed))
                return false;
            const schema = this._settings.settings_schema;
            const validated = [];
            for (const [key, val] of Object.entries(parsed)) {
                if (SKIP_CONFIG_KEYS.has(key) || isBridgePrivateKey(key) || !schema.has_key(key))
                    continue;
                const schemaKey = schema.get_key(key);
                const typeStr = schemaKey.get_value_type().dup_string();
                let variant = null;
                if (typeStr === 'b') {
                    if (typeof val !== 'boolean')
                        return false;
                    variant = GLib.Variant.new_boolean(val);
                } else if (typeStr === 'i') {
                    if (typeof val !== 'number' || !Number.isFinite(val))
                        return false;
                    const iv = Math.round(val);
                    if (iv < -2147483648 || iv > 2147483647)
                        return false;
                    variant = GLib.Variant.new_int32(iv);
                } else if (typeStr === 'd') {
                    if (typeof val !== 'number' || !Number.isFinite(val))
                        return false;
                    variant = GLib.Variant.new_double(Number(val));
                } else if (typeStr === 's') {
                    if (typeof val !== 'string')
                        return false;
                    variant = GLib.Variant.new_string(val);
                } else if (typeStr === 'as') {
                    if (!Array.isArray(val) || !val.every(item => typeof item === 'string'))
                        return false;
                    variant = GLib.Variant.new_strv(val);
                } else {
                    return false;
                }
                if (!schemaKey.range_check(variant))
                    return false;
                validated.push([key, variant]);
            }
            this._suppressApplyCount++;
            try {
                for (const [key, variant] of validated)
                    this._settings.set_value(key, variant);
            } finally {
                this._suppressApplyCount = Math.max(0, this._suppressApplyCount - 1);
            }
            this._scheduleApply(20);
            return true;
        } catch (_e) {
            return false;
        }
    }

    disable() {
        if (this._startupCompleteSigId && Main.layoutManager) {
            try {
                Main.layoutManager.disconnect(this._startupCompleteSigId);
            } catch (_e) {
                // ignore
            }
            this._startupCompleteSigId = 0;
        }
        if (this._postStartupTimerId) {
            GLib.source_remove(this._postStartupTimerId);
            this._postStartupTimerId = 0;
        }
        if (this._syncTimerId) {
            GLib.source_remove(this._syncTimerId);
            this._syncTimerId = 0;
        }
        if (this._settingsSigId && this._settings) {
            this._settings.disconnect(this._settingsSigId);
            this._settingsSigId = 0;
        }
        for (const sid of this._displaySigs || []) {
            try {
                global.display?.disconnect(sid);
            } catch (_e) {
                // ignore
            }
        }
        this._displaySigs = [];
        if (this._interfaceSchemeSigId && this._interfaceSettings) {
            try {
                this._interfaceSettings.disconnect(this._interfaceSchemeSigId);
            } catch (_e) {
                // ignore
            }
            this._interfaceSchemeSigId = 0;
        }
        this._interfaceSettings = null;

        this._wallpaper?.destroy();
        this._wallpaper = null;

        if (this._dbusImpl) {
            this._dbusImpl.unexport();
            this._dbusImpl = null;
        }
        if (this._dbusNameId) {
            Gio.bus_unown_name(this._dbusNameId);
            this._dbusNameId = 0;
        }

        this._island?.destroy();
        this._island = null;

        this._dropHub?.destroy();
        this._dropHub = null;

        this._powerMonitor?.destroy();
        this._powerMonitor = null;

        this._binder?.destroy();
        this._binder = null;

        this._style?.destroy();
        this._style = null;

        this._bms?.destroy();
        this._bms = null;

        if (this._settings) {
            this._settings.set_string('runtime-status-json', JSON.stringify({
                extensionActive: false,
                effectiveMode: 'paused',
                reason: '扩展已停用',
                activeEffects: 0,
            }));
            this._settings = null;
        }
    }
}
