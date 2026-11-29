import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

import { BmsCoordinator } from './core/bmsCoordinator.js';
import { DynamicStyle } from './core/dynamicStyle.js';
import { PowerMonitor } from './core/powerMonitor.js';
import { SurfaceBinder } from './core/surfaceBinder.js';
import { IslandController } from './island/islandController.js';
import { resolveEffectivePowerMode } from './shared/presets.js';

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
  </interface>
</node>`;

export default class LiquidGlassStudioExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._settingsSigId = 0;
        this._syncTimerId = 0;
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
            onStatsChanged: stats => {
                this._binderStats = stats;
                this._publishStatusSnapshot();
            },
        });
        this._island = new IslandController({
            onStatsChanged: () => this._publishStatusSnapshot(),
        });
        this._powerMonitor = new PowerMonitor(state => {
            this._powerState = state;
            this._scheduleApply(30);
        });
        this._powerState = this._powerMonitor.state;

        this._settingsSigId = this._settings.connect('changed', (_s, key) => {
            if (key === 'runtime-status-json' || key === 'bms-backup-json')
                return;
            this._scheduleApply(40);
        });

        this._binder.start();
        this._applyAll();
        this._exportDbus();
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
            islandClockMode: s.get_string('island-clock-mode'),
            islandPosition: s.get_string('island-position'),
            islandEnableMpris: s.get_boolean('island-enable-mpris'),
            islandEnableDbusApi: s.get_boolean('island-enable-dbus-api'),
            islandGlassRefraction: s.get_boolean('island-glass-refraction'),
            islandFollowAccent: s.get_boolean('island-follow-accent'),
            islandCompactMaxWidth: s.get_int('island-compact-max-width'),
            islandEnableNotifications: s.get_boolean('island-enable-notifications'),
            islandSuppressSystemBanner: s.get_boolean('island-suppress-system-banner'),
            islandPillGlow: s.get_boolean('island-pill-glow'),
            islandNotifPinnedApps: s.get_strv('island-notif-pinned-apps'),
            islandNotifMutedApps: s.get_strv('island-notif-muted-apps'),
        };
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
        const config = this._readConfig();
        this._effective = resolveEffectivePowerMode(config, this._powerState);
        this._style.apply(config, this._effective.mode);
        this._bms.sync(config, this._effective.mode);
        this._binder.update(config, this._effective.mode);
        this._island.update(config, this._effective.mode);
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
            updatedAt: Date.now(),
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
        return JSON.stringify(this._buildStatusPayload());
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

    disable() {
        if (this._syncTimerId) {
            GLib.source_remove(this._syncTimerId);
            this._syncTimerId = 0;
        }
        if (this._settingsSigId && this._settings) {
            this._settings.disconnect(this._settingsSigId);
            this._settingsSigId = 0;
        }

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
