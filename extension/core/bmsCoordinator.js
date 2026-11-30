import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import { parseRgbaColor } from '../shared/presets.js';

const BMS_UUID = 'blur-my-shell@aunetx';
const BMS_SCHEMA_ID = 'org.gnome.shell.extensions.blur-my-shell';
const D2D_UUID = 'dash-to-dock@micxgx.gmail.com';
const D2D_SCHEMA_ID = 'org.gnome.shell.extensions.dash-to-dock';

const LGS_DOCK_PIPELINE_ID = 'pipeline_lgs_dock_glass';
const LGS_POPUP_PIPELINE_ID = 'pipeline_lgs_popup_glass';
const LGS_PANEL_PIPELINE_ID = 'pipeline_lgs_panel_glass';
const ALL_LGS_PIPELINES = new Set([
    LGS_DOCK_PIPELINE_ID,
    LGS_POPUP_PIPELINE_ID,
    LGS_PANEL_PIPELINE_ID,
    'pipeline_lgs_liquid_glass',
]);

const BACKUP_KEYS = {
    'dash-to-dock': ['blur', 'pipeline', 'static-blur', 'style-dash-to-dock', 'override-background'],
    popup: [
        'blur', 'pipeline', 'static-blur', 'override-background', 'style-popup',
        'blur-notifications', 'blur-calendar', 'blur-quick-settings',
        'blur-menus', 'blur-osds',
        'notification-corner-radius', 'calendar-corner-radius', 'quick-settings-corner-radius',
        'menu-corner-radius',
    ],
    panel: ['blur', 'pipeline', 'static-blur', 'override-background', 'corner-radius'],
    appfolder: ['blur', 'pipeline', 'style-dialogs'],
};

function makeVariantFromValue(val) {
    if (typeof val === 'boolean')
        return new GLib.Variant('b', val);
    if (typeof val === 'number')
        return Number.isInteger(val) ? new GLib.Variant('i', val) : new GLib.Variant('d', val);
    if (typeof val === 'string')
        return new GLib.Variant('s', val);
    return null;
}

function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
}

export class BmsCoordinator {
    constructor(settings) {
        this._settings = settings;
        this._bmsRoot = null;
        this._bmsDock = null;
        this._bmsPopup = null;
        this._bmsPanel = null;
        this._bmsAppFolder = null;
        this._d2dSettings = null;
        this._interfaceSettings = null;
        this._available = false;
        this._synced = false;
        this._dockHoverTimerId = 0;
        this._dockHovered = false;
        this._lastConfig = null;
        this._lastEffectiveMode = 'touch-only';

        this._initBmsSchemas();
        this._initHelperSchemas();
    }

    get isAvailable() {
        return this._available;
    }

    get isSynced() {
        return this._synced;
    }

    _initBmsSchemas() {
        try {
            const schemaDir = GLib.build_filenamev([
                GLib.get_user_data_dir(),
                'gnome-shell',
                'extensions',
                BMS_UUID,
                'schemas',
            ]);
            if (!GLib.file_test(GLib.build_filenamev([schemaDir, 'gschemas.compiled']), GLib.FileTest.EXISTS))
                return;

            const source = Gio.SettingsSchemaSource.new_from_directory(
                schemaDir,
                Gio.SettingsSchemaSource.get_default(),
                false
            );
            const rootSchema = source.lookup(BMS_SCHEMA_ID, false);
            if (!rootSchema)
                return;

            this._bmsRoot = new Gio.Settings({ settings_schema: rootSchema });
            this._bmsDock = new Gio.Settings({ settings_schema: source.lookup(`${BMS_SCHEMA_ID}.dash-to-dock`, false) });
            this._bmsPopup = new Gio.Settings({ settings_schema: source.lookup(`${BMS_SCHEMA_ID}.popup`, false) });
            this._bmsPanel = new Gio.Settings({ settings_schema: source.lookup(`${BMS_SCHEMA_ID}.panel`, false) });
            const appFolderSchema = source.lookup(`${BMS_SCHEMA_ID}.appfolder`, false);
            if (appFolderSchema)
                this._bmsAppFolder = new Gio.Settings({ settings_schema: appFolderSchema });
            this._available = true;
        } catch (_err) {
            this._available = false;
        }
    }

    _initHelperSchemas() {
        try {
            this._interfaceSettings = new Gio.Settings({ schema_id: 'org.gnome.desktop.interface' });
        } catch (_e) {
            this._interfaceSettings = null;
        }

        try {
            const d2dDir = GLib.build_filenamev([
                GLib.get_user_data_dir(),
                'gnome-shell',
                'extensions',
                D2D_UUID,
                'schemas',
            ]);
            if (GLib.file_test(GLib.build_filenamev([d2dDir, 'gschemas.compiled']), GLib.FileTest.EXISTS)) {
                const src = Gio.SettingsSchemaSource.new_from_directory(
                    d2dDir,
                    Gio.SettingsSchemaSource.get_default(),
                    false
                );
                const schema = src.lookup(D2D_SCHEMA_ID, false);
                if (schema)
                    this._d2dSettings = new Gio.Settings({ settings_schema: schema });
            }
        } catch (_e) {
            this._d2dSettings = null;
        }
    }

    _isDarkMode() {
        try {
            return this._interfaceSettings?.get_string('color-scheme') === 'prefer-dark';
        } catch (_e) {
            return false;
        }
    }

    _doesDockAutoHide() {
        if (!this._d2dSettings)
            return true;
        try {
            const fixed = this._d2dSettings.get_boolean('dock-fixed');
            const autohide = this._d2dSettings.get_boolean('autohide');
            return !fixed && autohide;
        } catch (_e) {
            return true;
        }
    }

    _ensureBackup() {
        if (!this._available)
            return;
        const existing = this._settings.get_string('bms-backup-json');
        let snapshot = {};
        let dirty = false;
        if (existing && existing.trim().length > 2) {
            try {
                snapshot = JSON.parse(existing);
            } catch (_e) {
                snapshot = {};
            }
        }

        const childMap = {
            'dash-to-dock': this._bmsDock,
            popup: this._bmsPopup,
            panel: this._bmsPanel,
            appfolder: this._bmsAppFolder,
        };
        for (const [section, keys] of Object.entries(BACKUP_KEYS)) {
            const s = childMap[section];
            if (!s)
                continue;
            if (!snapshot[section]) {
                snapshot[section] = {};
                dirty = true;
            }
            for (const key of keys) {
                if (Object.hasOwn(snapshot[section], key))
                    continue;
                try {
                    snapshot[section][key] = s.get_value(key).deepUnpack();
                    dirty = true;
                } catch (_e) {
                    // Ignore missing optional key
                }
            }
        }
        if (dirty)
            this._settings.set_string('bms-backup-json', JSON.stringify(snapshot));
    }

    _buildPipelineVariant(name, idPrefix, opts) {
        const effectList = [];

        const lumDict = new GLib.VariantDict(null);
        lumDict.insert_value('type', new GLib.Variant('s', 'luminosity'));
        lumDict.insert_value('id', new GLib.Variant('s', `effect_${idPrefix}_luminosity`));
        const lumParams = new GLib.VariantDict(null);
        lumParams.insert_value('saturation_multiplicator', new GLib.Variant('d', opts.saturation ?? 1.12));
        lumDict.insert_value('params', lumParams.end());
        effectList.push(lumDict.end());

        const refDict = new GLib.VariantDict(null);
        refDict.insert_value('type', new GLib.Variant('s', 'refraction'));
        refDict.insert_value('id', new GLib.Variant('s', `effect_${idPrefix}_refraction`));
        const refParams = new GLib.VariantDict(null);
        refParams.insert_value('strength', new GLib.Variant('d', opts.strength));
        refParams.insert_value('blur_radius', new GLib.Variant('d', opts.blurRadius));
        refParams.insert_value('edge_size', new GLib.Variant('d', opts.edgeSize));
        refParams.insert_value('falloff', new GLib.Variant('d', opts.falloff));
        refParams.insert_value('refraction_style', new GLib.Variant('d', opts.refractionStyle));
        refParams.insert_value('rim_width', new GLib.Variant('d', opts.rimWidth));
        refParams.insert_value('reach', new GLib.Variant('d', opts.reach));
        refParams.insert_value('rgb_fringing', new GLib.Variant('d', opts.rgbFringing));
        refParams.insert_value('gloss', new GLib.Variant('d', opts.gloss));
        refParams.insert_value('fresnel_angle', new GLib.Variant('d', opts.fresnelAngle));
        refParams.insert_value('fresnel_width', new GLib.Variant('d', opts.fresnelWidth));
        refParams.insert_value('fresnel_two_sided', new GLib.Variant('b', true));
        refParams.insert_value('specular_strength', new GLib.Variant('d', opts.specularStrength));
        refParams.insert_value('edge_shadow', new GLib.Variant('d', opts.edgeShadow));
        refParams.insert_value('edge_glow', new GLib.Variant('d', opts.edgeGlow));
        refParams.insert_value('tint', new GLib.Variant('d', opts.tint));
        refParams.insert_value('tint_color', new GLib.Variant('(dddd)', opts.tintColor));
        refParams.insert_value('shadow', new GLib.Variant('d', opts.shadow));
        refDict.insert_value('params', refParams.end());
        effectList.push(refDict.end());

        if ((opts.frostNoise ?? 0) > 0.005) {
            const noiseDict = new GLib.VariantDict(null);
            noiseDict.insert_value('type', new GLib.Variant('s', 'noise'));
            noiseDict.insert_value('id', new GLib.Variant('s', `effect_${idPrefix}_noise`));
            const noiseParams = new GLib.VariantDict(null);
            noiseParams.insert_value('noise', new GLib.Variant('d', opts.frostNoise));
            noiseDict.insert_value('params', noiseParams.end());
            effectList.push(noiseDict.end());
        }

        const effectsArray = new GLib.Variant('av', effectList);
        const pipelineDict = new GLib.VariantDict(null);
        pipelineDict.insert_value('name', new GLib.Variant('s', name));
        pipelineDict.insert_value('effects', effectsArray);
        return pipelineDict.end();
    }

    _upsertPipelines(config) {
        const dark = this._isDarkMode();
        const activeTintStr = (config.adaptiveThemeTint && dark)
            ? config.darkModeTintColor
            : config.tintColor;
        const baseTint = parseRgbaColor(activeTintStr, [1, 1, 1, 0.22]);

        const dockBoost = clamp(Number(config.dockGlassBoost ?? 1.25), 0.6, 1.8);
        const snell = clamp(Number(config.snellCurve ?? 0.52), 0.0, 1.0);
        const reach = clamp(Number(config.refractionReach ?? 14), 0, 48);
        const fresnelWidth = clamp(Number(config.fresnelWidth ?? 2.1), 0.5, 5.0);

        // 1. Dock pipeline: vivid curved-lens iOS 27 glass with bright specular rim
        const dockPipeline = this._buildPipelineVariant('Liquid Glass Dock', 'lgs_dock', {
            saturation: 1.15,
            strength: clamp(config.refractionStrength * dockBoost, 0.0, 1.0),
            blurRadius: clamp(Math.min(config.blurRadius, 6), 0, 48),
            edgeSize: clamp(config.bezelWidth * (0.9 + 0.15 * dockBoost), 4, 120),
            falloff: config.glassThickness,
            refractionStyle: snell,
            rimWidth: config.rimSpread,
            reach,
            rgbFringing: clamp(config.rgbFringing * dockBoost, 0.0, 1.0),
            gloss: clamp(config.fresnelGloss * 1.08, 0.0, 1.0),
            fresnelAngle: config.fresnelAngle,
            fresnelWidth,
            specularStrength: clamp(config.specularStrength * dockBoost, 0.0, 1.0),
            edgeShadow: config.edgeBorder,
            edgeGlow: clamp(config.edgeGlow * dockBoost, 0.0, 1.0),
            tint: clamp(config.tintStrength * 0.85, 0.0, 1.0),
            tintColor: parseRgbaColor(config.tintColor, [1, 1, 1, 0.22]),
            shadow: 0.18,
            frostNoise: config.frostNoise,
        });

        // 2. Popup pipeline: real underlying-window refraction + readable frosted tint
        const popupTintColor = dark
            ? [0.10, 0.12, 0.16, 0.88]
            : [baseTint[0], baseTint[1], baseTint[2], Math.max(baseTint[3] ?? 0.22, 0.82)];
        const popupTintAmount = dark
            ? clamp(Math.max(config.tintStrength + 0.42, 0.58), 0.48, 0.80)
            : clamp(Math.max(config.tintStrength + 0.34, 0.48), 0.38, 0.74);

        const popupPipeline = this._buildPipelineVariant('Liquid Glass Popup', 'lgs_popup', {
            saturation: 1.12,
            strength: clamp(config.refractionStrength, 0.0, 1.0),
            blurRadius: clamp(Math.max(18, config.blurRadius * 3 + 6), 0, 48),
            edgeSize: config.bezelWidth,
            falloff: config.glassThickness,
            refractionStyle: snell,
            rimWidth: config.rimSpread,
            reach: clamp(reach + 2, 0, 48),
            rgbFringing: config.rgbFringing,
            gloss: config.fresnelGloss,
            fresnelAngle: config.fresnelAngle,
            fresnelWidth,
            specularStrength: clamp(config.specularStrength * 1.1, 0.0, 1.0),
            edgeShadow: config.edgeBorder,
            edgeGlow: config.edgeGlow,
            tint: popupTintAmount,
            tintColor: popupTintColor,
            shadow: 0.20,
            frostNoise: config.frostNoise,
        });

        // 3. Top panel pipeline: crisp low-power static glass
        const panelPipeline = this._buildPipelineVariant('Liquid Glass Panel', 'lgs_panel', {
            saturation: 1.08,
            strength: clamp(config.refractionStrength * 0.72, 0.0, 1.0),
            blurRadius: clamp(Math.max(4, config.blurRadius), 0, 48),
            edgeSize: clamp(Math.min(config.bezelWidth, 20), 4, 48),
            falloff: config.glassThickness,
            refractionStyle: snell * 0.6,
            rimWidth: config.rimSpread,
            reach: Math.min(8, reach),
            rgbFringing: config.rgbFringing * 0.65,
            gloss: config.fresnelGloss * 0.85,
            fresnelAngle: config.fresnelAngle,
            fresnelWidth: clamp(fresnelWidth * 0.85, 0.5, 5.0),
            specularStrength: clamp(config.specularStrength * 0.75, 0.0, 1.0),
            edgeShadow: config.edgeBorder * 0.7,
            edgeGlow: config.edgeGlow * 0.75,
            tint: clamp(config.topBarOpacity * 0.75, 0.05, 0.65),
            tintColor: parseRgbaColor(config.topBarTintColor, [0.09, 0.11, 0.14, 0.24]),
            shadow: 0.12,
            frostNoise: 0.0,
        });

        const current = this._bmsRoot.get_value('pipelines');
        const builder = new GLib.VariantBuilder(new GLib.VariantType('a{sa{sv}}'));
        const count = current.n_children();
        for (let i = 0; i < count; i++) {
            const entry = current.get_child_value(i);
            const key = entry.get_child_value(0).get_string()[0];
            if (ALL_LGS_PIPELINES.has(key))
                continue;
            builder.add_value(entry);
        }

        const addEntry = (id, variant) => {
            const entryBuilder = new GLib.VariantBuilder(new GLib.VariantType('{sa{sv}}'));
            entryBuilder.add_value(new GLib.Variant('s', id));
            entryBuilder.add_value(variant);
            builder.add_value(entryBuilder.end());
        };
        addEntry(LGS_DOCK_PIPELINE_ID, dockPipeline);
        addEntry(LGS_POPUP_PIPELINE_ID, popupPipeline);
        addEntry(LGS_PANEL_PIPELINE_ID, panelPipeline);

        this._bmsRoot.set_value('pipelines', builder.end());
    }

    _shouldUseLiveDockBackdrop(config, effectiveMode) {
        if (effectiveMode === 'adaptive')
            return true;
        if (effectiveMode !== 'touch-only')
            return false;
        if (config.idleDockBackdrop === 'keep-dynamic')
            return true;
        if (config.idleDockBackdrop === 'smart-live')
            return Boolean(config.dockLiveBackdropWhenAutohide && this._doesDockAutoHide());
        return Boolean(config.touchUpgradeDockRefraction && this._dockHovered);
    }

    sync(config, effectiveMode) {
        this._lastConfig = config;
        this._lastEffectiveMode = effectiveMode;
        if (!this._available || !config.syncBlurMyShell) {
            this._synced = false;
            return;
        }

        this._ensureBackup();
        this._upsertPipelines(config);

        const isActiveShaderMode = effectiveMode === 'touch-only' || effectiveMode === 'adaptive';
        const isDynamic = effectiveMode === 'adaptive';

        // 1. Dock settings
        if (config.applyDock && isActiveShaderMode) {
            this._bmsDock.set_string('pipeline', LGS_DOCK_PIPELINE_ID);
            this._bmsDock.set_boolean('override-background', true);
            if (config.dockPreserveTint)
                this._bmsDock.set_int('style-dash-to-dock', 0);

            const useLiveDock = this._shouldUseLiveDockBackdrop(config, effectiveMode);
            if (effectiveMode === 'touch-only' && config.idleDockBackdrop === 'css-only' && !useLiveDock) {
                this._bmsDock.set_boolean('blur', false);
                this._bmsDock.set_boolean('static-blur', true);
            } else {
                this._bmsDock.set_boolean('blur', true);
                this._bmsDock.set_boolean('static-blur', !useLiveDock);
            }
        } else {
            this._bmsDock.set_boolean('static-blur', true);
            if (effectiveMode === 'paused')
                this._bmsDock.set_boolean('blur', false);
        }

        // 2. Popups (ALL top-bar menus, DateMenu, AppsMenu, QuickSettings, Notifications, Hover Preview, Island Cards)
        const anyPopupEnabled = config.applyNotifications
            || config.applyNotificationCenter
            || config.applyQuickSettings
            || config.applyDockPreview
            || config.applyPanelMenus
            || (config.islandEnabled && config.islandGlassRefraction);

        if (anyPopupEnabled && isActiveShaderMode) {
            const useLivePopup = isDynamic || Boolean(config.popupLiveBackdrop);
            this._bmsPopup.set_string('pipeline', LGS_POPUP_PIPELINE_ID);
            this._bmsPopup.set_boolean('blur', true);
            // Popups are closed 99% of the time -> static-blur=false refracts real underlying windows with 0 idle GPU!
            this._bmsPopup.set_boolean('static-blur', !useLivePopup);
            this._bmsPopup.set_boolean('override-background', true);
            this._bmsPopup.set_int('style-popup', 0);
            this._bmsPopup.set_boolean('blur-notifications', config.applyNotifications);
            this._bmsPopup.set_boolean('blur-calendar', config.applyNotificationCenter);
            this._bmsPopup.set_boolean('blur-quick-settings', config.applyQuickSettings);
            this._bmsPopup.set_boolean('blur-menus', Boolean(config.applyPanelMenus || config.applyQuickSettings));
            this._bmsPopup.set_int('notification-corner-radius', config.cornerRadius);
            this._bmsPopup.set_int('calendar-corner-radius', Math.min(36, config.cornerRadius + 4));
            this._bmsPopup.set_int('quick-settings-corner-radius', Math.min(38, config.cornerRadius + 6));
            try {
                this._bmsPopup.set_int('menu-corner-radius', config.cornerRadius);
            } catch (_e) {
                // Ignore if absent
            }
        } else {
            this._bmsPopup.set_boolean('blur', false);
            this._bmsPopup.set_boolean('static-blur', true);
        }

        // 3. AppFolder (Overview folders: 0 cost outside Overview!)
        if (this._bmsAppFolder) {
            if (config.applyOverviewGlass && isActiveShaderMode) {
                this._bmsAppFolder.set_string('pipeline', LGS_POPUP_PIPELINE_ID);
                this._bmsAppFolder.set_boolean('blur', true);
                try {
                    this._bmsAppFolder.set_int('style-dialogs', 1);
                } catch (_e) {
                    // Ignore
                }
            } else if (effectiveMode === 'paused') {
                this._bmsAppFolder.set_boolean('blur', false);
            }
        }

        // 4. Top panel (ultra-low-power static wallpaper glass by default)
        if (config.applyTopBar && isActiveShaderMode) {
            if (config.topBarStyle === 'eco-css') {
                this._bmsPanel.set_boolean('blur', false);
                this._bmsPanel.set_boolean('static-blur', true);
            } else {
                this._bmsPanel.set_string('pipeline', LGS_PANEL_PIPELINE_ID);
                this._bmsPanel.set_boolean('blur', true);
                this._bmsPanel.set_boolean('static-blur', !isDynamic);
                this._bmsPanel.set_boolean('override-background', true);
                try {
                    this._bmsPanel.set_int(
                        'corner-radius',
                        config.topBarStyle === 'floating-pill' ? 16 : 0
                    );
                } catch (_e) {
                    // Older BMS schema without panel corner-radius
                }
            }
        } else {
            this._bmsPanel.set_boolean('static-blur', true);
            if (effectiveMode === 'paused')
                this._bmsPanel.set_boolean('blur', false);
        }

        this._synced = true;
    }

    setDockHovered(hovered) {
        if (!this._available || !this._lastConfig)
            return;
        const cfg = this._lastConfig;
        if (!cfg.syncBlurMyShell || !cfg.applyDock || !cfg.touchUpgradeDockRefraction)
            return;
        if (this._lastEffectiveMode !== 'touch-only')
            return;

        // If already running smart-live auto-hide refraction, no toggle needed
        if (cfg.idleDockBackdrop === 'smart-live' && cfg.dockLiveBackdropWhenAutohide && this._doesDockAutoHide())
            return;

        if (this._dockHoverTimerId) {
            GLib.source_remove(this._dockHoverTimerId);
            this._dockHoverTimerId = 0;
        }

        if (hovered) {
            this._dockHovered = true;
            this._bmsDock.set_boolean('blur', true);
            this._bmsDock.set_boolean('static-blur', false);
            return;
        }

        const delay = Math.max(80, Number(cfg.idleCooldownMs) || 260);
        this._dockHoverTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            this._dockHoverTimerId = 0;
            this._dockHovered = false;
            if (!this._available)
                return GLib.SOURCE_REMOVE;
            if (cfg.idleDockBackdrop === 'css-only') {
                this._bmsDock.set_boolean('blur', false);
            } else if (cfg.idleDockBackdrop === 'static-glass' || cfg.idleDockBackdrop === 'smart-live') {
                this._bmsDock.set_boolean('blur', true);
                this._bmsDock.set_boolean('static-blur', true);
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    restoreBackup() {
        if (this._dockHoverTimerId) {
            GLib.source_remove(this._dockHoverTimerId);
            this._dockHoverTimerId = 0;
        }
        this._dockHovered = false;
        this._synced = false;

        if (!this._available)
            return false;

        const raw = this._settings.get_string('bms-backup-json');
        if (!raw || raw.trim().length < 2)
            return false;

        try {
            const snapshot = JSON.parse(raw);
            const childMap = {
                'dash-to-dock': this._bmsDock,
                popup: this._bmsPopup,
                panel: this._bmsPanel,
                appfolder: this._bmsAppFolder,
            };
            for (const [section, entries] of Object.entries(snapshot)) {
                const target = childMap[section];
                if (!target || !entries)
                    continue;
                for (const [key, val] of Object.entries(entries)) {
                    const variant = makeVariantFromValue(val);
                    if (variant)
                        target.set_value(key, variant);
                }
            }
            this._settings.set_string('bms-backup-json', '');
            return true;
        } catch (_err) {
            return false;
        }
    }

    destroy() {
        if (this._dockHoverTimerId) {
            GLib.source_remove(this._dockHoverTimerId);
            this._dockHoverTimerId = 0;
        }
        this.restoreBackup();
        this._bmsRoot = null;
        this._bmsDock = null;
        this._bmsPopup = null;
        this._bmsPanel = null;
        this._bmsAppFolder = null;
        this._d2dSettings = null;
        this._interfaceSettings = null;
    }
}
