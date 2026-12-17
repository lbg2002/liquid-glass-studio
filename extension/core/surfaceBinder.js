import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Graphene from 'gi://Graphene';
import Meta from 'gi://Meta';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { LiquidLensOverlayEffect } from '../effects/liquidLensEffect.js';
import { parseRgbaColor, resolveShimmerColors } from '../shared/presets.js';

const CENTER_PIVOT = new Graphene.Point({ x: 0.5, y: 0.5 });
const BMS_OPT_IN_CLASS = 'bms-popup-blur-target';

export class SurfaceBinder {
    constructor({ onDockHoverChanged, onStatsChanged, onPanelDoubleClick }) {
        this._onDockHoverChanged = onDockHoverChanged;
        this._onStatsChanged = onStatsChanged;
        this._onPanelDoubleClick = onPanelDoubleClick;

        this._config = null;
        this._effectiveMode = 'touch-only';
        this._bindings = new Map(); // actor -> record
        this._globalSignals = [];
        this._watchedMenus = new Map();
        this._popupWatches = new Map();
        this._windowWatches = new Map(); // MetaWindow -> [ids]
        this._overviewVisible = false;
        this._watchedContainers = new Map(); // container -> [ids]
        this._retryContainer = null;
        this._dockContainer = null;
        this._dockActor = null;
        this._dockBg = null;
        this._previewPopup = null;
        this._rescanTimerId = 0;

        this._focusRing = null;
        this._focusWin = null;
        this._focusWinSignals = [];
        this._hasMaximizedPrimary = false;
    }

    getStats() {
        let activeEffects = 0;
        for (const rec of this._bindings.values()) {
            if (!rec.destroyed && rec.effect && rec.actor.get_effects().includes(rec.effect))
                activeEffects++;
        }
        return {
            activeEffects,
            boundActors: this._bindings.size,
            dockDetected: Boolean(this._dockBg),
            previewDetected: Boolean(this._previewPopup),
        };
    }

    _emitStats() {
        this._onStatsChanged?.(this.getStats());
    }

    update(config, effectiveMode) {
        this._config = config;
        this._effectiveMode = effectiveMode;

        if (effectiveMode === 'paused') {
            this.clearBindings();
            this._syncFocusRing();
            return;
        }

        for (const rec of [...this._bindings.values()]) {
            if (!this._shouldKeepBinding(rec.kind) || (rec.overview && !config.applyOverviewGlass)) {
                this._unbindActor(rec.actor);
                continue;
            }
            if (!this._shadersAllowed() || (rec.kind === 'panel' && !config.topBarTouchLiquid))
                this._resetInteraction(rec);
            this._applyClasses(rec);
            if (rec.effect) {
                rec.effect.updateParams(this._lensParams(rec.kind));
                rec.effect.setDurationMs(config.reduceMotion ? 0 : config.springDurationMs);
            }
        }

        this._syncWindowWatches();
        this._syncFocusRing();
        this._scanAll();
        this._emitStats();
    }

    start() {
        this._globalSignals.push([
            Main.uiGroup,
            Main.uiGroup.connect('child-added', (_parent, actor) => {
                this._handleUiGroupChild(actor);
            }),
        ]);

        if (Main.messageTray?._bannerBin) {
            const bin = Main.messageTray._bannerBin;
            this._watchContainer(bin, child => this._bindBannerCandidate(child));
        }

        this._watchPanelMenus();
        this._overviewVisible = Boolean(Main.overview.visible);
        this._globalSignals.push([Main.overview, Main.overview.connect('showing', () => {
            this._overviewVisible = true;
            this._bindOverview();
            this._refreshPanelClass();
            this._syncFocusRing();
        })]);
        this._globalSignals.push([Main.overview, Main.overview.connect('hiding', () => {
            this._overviewVisible = false;
            for (const rec of [...this._bindings.values()]) {
                if (rec.overview || rec.kind === 'overview-search' || rec.kind === 'overview-folder')
                    this._unbindActor(rec.actor);
                else
                    this._resetInteraction(rec);
            }
            this._refreshPanelClass();
            this._syncFocusRing();
            this._emitStats();
        })]);

        if (global.display) {
            this._globalSignals.push([
                global.display,
                global.display.connect('window-created', (_d, win) => {
                    this._watchMetaWindow(win);
                    this._recomputeMaximizedState();
                }),
            ]);
            this._globalSignals.push([
                global.display,
                global.display.connect('notify::focus-window', () => {
                    this._syncFocusRing();
                    this._recomputeMaximizedState();
                }),
            ]);
            this._globalSignals.push([
                global.display,
                global.display.connect('window-entered-monitor', () => {
                    this._recomputeMaximizedState();
                }),
            ]);
            this._globalSignals.push([
                global.display,
                global.display.connect('window-left-monitor', () => {
                    this._recomputeMaximizedState();
                }),
            ]);
        }
        if (global.workspace_manager) {
            this._globalSignals.push([
                global.workspace_manager,
                global.workspace_manager.connect('active-workspace-changed', () => {
                    this._recomputeMaximizedState();
                    this._syncFocusRing();
                }),
            ]);
        }

        this._syncWindowWatches();
        this._scanAll();
        this._emitStats();
    }

    _shouldKeepBinding(kind) {
        const c = this._config;
        if (!c)
            return false;
        switch (kind) {
        case 'dock-bg':
            return c.applyDock;
        case 'dock-icon':
            return c.applyDockIcons;
        case 'preview-popup':
        case 'preview-card':
            return c.applyDockPreview;
        case 'notification':
            return c.applyNotifications;
        case 'popover':
            return c.applyNotificationCenter || c.applyQuickSettings || c.applyPanelMenus;
        case 'notif-center-card':
            return c.applyNotificationCenter || c.applyPanelMenus;
        case 'menu-item':
            return c.applyPanelMenus;
        case 'overview-search':
        case 'overview-folder':
            return c.applyOverviewGlass;
        case 'qs-toggle':
            return c.applyQuickSettings || c.applyPanelMenus;
        case 'panel':
            return c.applyTopBar;
        case 'panel-btn':
            return c.applyTopBar && c.topBarTouchLiquid;
        case 'system-osd':
        case 'system-switcher':
            return Boolean(c.applySystemOsds);
        default:
            return false;
        }
    }

    _lensParams(kind) {
        const c = this._config;
        const baseRadius = Number(c?.cornerRadius) || 22;
        let radius = baseRadius;
        if (kind === 'dock-icon' || kind === 'preview-card')
            radius = Math.max(10, baseRadius - 6);
        else if (kind === 'panel')
            radius = this._shouldPanelFloat() ? 16 : 0;
        else if (kind === 'panel-btn' || kind === 'menu-item' || kind === 'overview-search')
            radius = 99;
        else if (kind === 'overview-folder')
            radius = Math.max(20, baseRadius + 6);
        else if (kind === 'popover' || kind === 'system-osd' || kind === 'system-switcher')
            radius = Math.min(34, baseRadius + 4);

        const shimmer = resolveShimmerColors(c);
        const dockBoost = kind === 'dock-bg'
            ? 1 + (Math.max(0.6, Math.min(1.8, Number(c?.dockGlassBoost ?? 1.25))) - 1) * 0.35
            : 1;
        return {
            radius,
            specular: Math.min(1, (c?.specularStrength ?? 0.26) * dockBoost),
            fresnel: Math.min(1, (c?.fresnelGloss ?? 0.85) * dockBoost),
            angle: c?.fresnelAngle ?? 0,
            fringing: c?.rgbFringing ?? 0.10,
            tint: parseRgbaColor(c?.tintColor, [1, 1, 1, 0.22]),
            edgeGlow: c?.edgeGlow ?? 0.38,
            pressBoost: c?.pressRefractionBoost ?? 0.35,
            shimmerMode: shimmer.mode,
            shimmerPrimary: shimmer.primary,
            shimmerSecondary: shimmer.secondary,
            shimmerIntensity: shimmer.intensity,
            sweepWidth: c?.shimmerBandWidth ?? 0.28,
        };
    }

    _shadersAllowed() {
        return this._effectiveMode === 'touch-only' || this._effectiveMode === 'adaptive';
    }

    _applyClasses(rec) {
        const { actor, kind } = rec;
        if (!actor || !actor.add_style_class_name)
            return;
        if (kind === 'dock-bg')
            actor.add_style_class_name('lgs-dock-surface');
        else if (kind === 'dock-icon')
            actor.add_style_class_name('lgs-dock-icon');
        else if (kind === 'preview-popup') {
            actor.add_style_class_name('lgs-glass-preview');
            if (this._config?.syncBlurMyShell && this._shadersAllowed())
                actor.add_style_class_name(BMS_OPT_IN_CLASS);
            else
                actor.remove_style_class_name(BMS_OPT_IN_CLASS);
        } else if (kind === 'preview-card')
            actor.add_style_class_name('lgs-glass-preview-card');
        else if (kind === 'notification' || kind === 'notif-center-card')
            actor.add_style_class_name('lgs-glass-notification');
        else if (kind === 'popover')
            actor.add_style_class_name('lgs-glass-popover');
        else if (kind === 'menu-item' || kind === 'qs-toggle')
            actor.add_style_class_name('lgs-menu-item');
        else if (kind === 'overview-search')
            actor.add_style_class_name('lgs-glass-search');
        else if (kind === 'overview-folder')
            actor.add_style_class_name('lgs-glass-folder');
        else if (kind === 'panel') {
            if (this._config?.topBarBorderless) {
                actor.remove_style_class_name('lgs-panel-static');
                actor.remove_style_class_name('lgs-panel-static-solid');
                actor.remove_style_class_name('lgs-panel-floating');
                actor.add_style_class_name('lgs-panel-borderless');
            } else {
                actor.remove_style_class_name('lgs-panel-borderless');
                const wantFloating = this._shouldPanelFloat();
                const wantSolidStatic = !wantFloating && Boolean(
                    this._config?.topBarSmartAdaptive && this._hasMaximizedPrimary && !this._overviewVisible
                );
                actor.remove_style_class_name(wantFloating ? 'lgs-panel-static' : 'lgs-panel-floating');
                actor.add_style_class_name(wantFloating ? 'lgs-panel-floating' : 'lgs-panel-static');
                if (wantSolidStatic)
                    actor.add_style_class_name('lgs-panel-static-solid');
                else
                    actor.remove_style_class_name('lgs-panel-static-solid');
            }
            actor.queue_relayout?.();
        } else if (kind === 'panel-btn') {
            actor.add_style_class_name('lgs-panel-button');
        } else if (kind === 'system-osd' || kind === 'system-switcher') {
            actor.add_style_class_name('lgs-glass-popover');
            if (this._config?.syncBlurMyShell && this._shadersAllowed())
                actor.add_style_class_name(BMS_OPT_IN_CLASS);
            else
                actor.remove_style_class_name(BMS_OPT_IN_CLASS);
        }
    }

    _removeClasses(rec) {
        const { actor } = rec;
        if (!actor || !actor.remove_style_class_name)
            return;
        for (const cls of [
            'lgs-dock-surface',
            'lgs-dock-icon',
            'lgs-glass-preview',
            'lgs-glass-preview-card',
            'lgs-glass-notification',
            'lgs-glass-popover',
            'lgs-menu-item',
            'lgs-glass-search',
            'lgs-glass-folder',
            'lgs-panel-static',
            'lgs-panel-static-solid',
            'lgs-panel-floating',
            'lgs-panel-borderless',
            'lgs-panel-button',
            'lgs-hovered',
            'lgs-pressed',
            BMS_OPT_IN_CLASS,
        ]) {
            actor.remove_style_class_name(cls);
        }
    }

    _ensureEffect(rec) {
        if (rec.destroyed || rec.cleaning || !this._shadersAllowed())
            return null;
        // Never attach full-bar edge highlight lens to Main.panel; only local panel buttons glow on hover.
        if (rec.kind === 'panel')
            return null;

        if (!rec.effect) {
            rec.effect = new LiquidLensOverlayEffect(this._lensParams(rec.kind));
            rec.effect.setDurationMs(this._config?.springDurationMs ?? 190);
        }
        if (!rec.actor.get_effects().includes(rec.effect)) {
            rec.actor.add_effect(rec.effect);
            this._emitStats();
        }
        return rec.effect;
    }

    _detachEffect(rec) {
        if (!rec.effect)
            return;
        const effect = rec.effect;
        rec.effect = null;
        if (!rec.destroyed && rec.actor.get_effects().includes(effect)) {
            rec.actor.remove_effect(effect);
            this._emitStats();
        }
        effect.destroy();
    }

    _cancelCooldown(rec) {
        if (rec.cooldownId) {
            GLib.source_remove(rec.cooldownId);
            rec.cooldownId = 0;
        }
    }

    _scheduleDetach(rec) {
        this._cancelCooldown(rec);
        if (rec.destroyed || rec.cleaning) return;
        const cooldown = Math.max(80, Number(this._config?.idleCooldownMs) || 260);
        rec.cooldownId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, cooldown, () => {
            rec.cooldownId = 0;
            if (!rec.destroyed && !rec.cleaning && !rec.hovered && !rec.pressed)
                this._detachEffect(rec);
            return GLib.SOURCE_REMOVE;
        });
    }

    _updatePointer(rec, event) {
        if (!rec.effect || !this._config?.hoverSpecularFollow)
            return;
        const [sx, sy] = event.get_coords();
        const [ok, lx, ly] = rec.actor.transform_stage_point(sx, sy);
        if (!ok || rec.actor.width <= 0 || rec.actor.height <= 0)
            return;
        rec.effect.setPointerNormalized(lx / rec.actor.width, ly / rec.actor.height);
    }

    _animateScale(rec, targetScale, mode, durationMs) {
        if (!rec.scalable || !rec.actor)
            return;
        if (!rec.savedPivot) {
            const pivot = rec.actor.pivot_point;
            rec.savedPivot = pivot
                ? new Graphene.Point({ x: pivot.x, y: pivot.y })
                : new Graphene.Point({ x: 0, y: 0 });
            rec.actor.pivot_point = CENTER_PIVOT;
        }
        if (this._config?.reduceMotion) {
            rec.actor.remove_transition?.('scale-x');
            rec.actor.remove_transition?.('scale-y');
            rec.actor.scale_x = rec.actor.scale_y = 1;
            return;
        }
        const capped = rec.kind === 'panel-btn'
            ? Math.min(targetScale, 1.05)
            : targetScale;
        rec.actor.ease({
            scale_x: capped,
            scale_y: capped,
            duration: durationMs,
            mode,
        });
    }

    _beginHover(rec, event = null) {
        if (rec.destroyed || rec.cleaning) return;
        if (this._effectiveMode === 'paused')
            return;
        if ((rec.kind === 'panel' || rec.kind === 'panel-btn') && !this._config?.topBarTouchLiquid)
            return;

        if (rec.kind === 'menu-item') {
            for (const other of this._bindings.values()) {
                if (other !== rec && other.kind === 'menu-item' && other.hovered)
                    this._endHover(other);
            }
        }

        if (rec.hovered) {
            if (event && rec.effect)
                this._updatePointer(rec, event);
            return;
        }

        rec.hovered = true;
        this._cancelCooldown(rec);
        rec.actor.add_style_class_name?.('lgs-hovered');

        if (rec.kind === 'dock-bg')
            this._onDockHoverChanged?.(true);

        const effect = this._ensureEffect(rec);
        if (effect) {
            if (event)
                this._updatePointer(rec, event);
            effect.setHoverTarget(true);
            if (this._config?.shimmerSweepOnTouch && this._config?.shimmerStyle !== 'none')
                effect.triggerSweep(this._config?.shimmerSweepDurationMs ?? 380);
            if (this._config?.hoverSpecularFollow && !rec.motionId) {
                rec.motionId = rec.actor.connect('motion-event', (_act, ev) => {
                    this._updatePointer(rec, ev);
                    return Clutter.EVENT_PROPAGATE;
                });
            }
        }

        if (rec.scalable) {
            const scale = Number(this._config?.hoverScale) || 1.06;
            const dur = Number(this._config?.springDurationMs) || 190;
            this._animateScale(rec, scale, Clutter.AnimationMode.EASE_OUT_CUBIC, dur);
        }
    }

    _endHover(rec) {
        if (rec.destroyed || rec.cleaning) return;
        if (!rec.hovered && !rec.pressed && !rec.effect && !rec.actor.has_style_class_name?.('lgs-hovered'))
            return;

        rec.hovered = false;
        rec.pressed = false;
        rec.actor.remove_style_class_name?.('lgs-hovered');
        rec.actor.remove_style_class_name?.('lgs-pressed');

        if (rec.kind === 'dock-bg')
            this._onDockHoverChanged?.(false);

        if (rec.motionId) {
            rec.actor.disconnect(rec.motionId);
            rec.motionId = 0;
        }

        if (rec.effect) {
            rec.effect.setPressTarget(false);
            rec.effect.setHoverTarget(false);
            this._scheduleDetach(rec);
        }

        if (rec.scalable) {
            const dur = Number(this._config?.springDurationMs) || 190;
            this._animateScale(rec, 1.0, Clutter.AnimationMode.EASE_OUT_CUBIC, dur);
        }
    }

    _bindInteractive(actor, kind, options = {}) {
        if (!actor || this._bindings.has(actor) || this._effectiveMode === 'paused' || !this._shouldKeepBinding(kind))
            return;

        const interactive = options.interactive ?? true;
        const scalable = options.scalable ?? false;

        const rec = {
            actor,
            kind,
            interactive,
            scalable,
            overview: options.overview ?? false,
            hovered: false,
            pressed: false,
            effect: null,
            cooldownId: 0,
            motionId: 0,
            signals: [],
            savedPivot: null,
            destroyed: false,
            cleaning: false,
        };

        this._applyClasses(rec);

        if (interactive) {
            rec.signals.push(actor.connect('enter-event', (_a, event) => {
                this._beginHover(rec, event);
                return Clutter.EVENT_PROPAGATE;
            }));

            rec.signals.push(actor.connect('leave-event', () => {
                this._endHover(rec);
                return Clutter.EVENT_PROPAGATE;
            }));

            if ('hover' in actor) {
                rec.signals.push(actor.connect('notify::hover', () => {
                    if (actor.hover)
                        this._beginHover(rec, null);
                    else
                        this._endHover(rec);
                }));
            }

            rec.signals.push(actor.connect('button-press-event', (_a, event) => {
                if (rec.destroyed || rec.cleaning || this._effectiveMode === 'paused')
                    return Clutter.EVENT_PROPAGATE;
                if ((kind === 'panel' || kind === 'panel-btn') && !this._config?.topBarTouchLiquid)
                    return Clutter.EVENT_PROPAGATE;

                if (kind === 'menu-item') {
                    for (const other of this._bindings.values()) {
                        if (other !== rec && other.kind === 'menu-item' && other.hovered)
                            this._endHover(other);
                    }
                }

                rec.pressed = true;
                this._cancelCooldown(rec);
                actor.add_style_class_name?.('lgs-pressed');

                const effect = this._ensureEffect(rec);
                if (effect) {
                    this._updatePointer(rec, event);
                    effect.setPressTarget(true);
                    if (this._config?.shimmerSweepOnTouch && this._config?.shimmerStyle !== 'none')
                        effect.triggerSweep(Math.max(160, (this._config?.shimmerSweepDurationMs ?? 380) * 0.78));
                }

                if (scalable) {
                    const scale = Number(this._config?.pressScale) || 0.94;
                    this._animateScale(rec, scale, Clutter.AnimationMode.EASE_OUT_QUAD, 90);
                }
                return Clutter.EVENT_PROPAGATE;
            }));

            rec.signals.push(actor.connect('button-release-event', () => {
                if (rec.destroyed || rec.cleaning) return Clutter.EVENT_PROPAGATE;
                rec.pressed = false;
                actor.remove_style_class_name?.('lgs-pressed');
                if (rec.effect) {
                    rec.effect.setPressTarget(false);
                    if (!rec.hovered)
                        this._scheduleDetach(rec);
                }

                if (scalable) {
                    const target = rec.hovered ? (Number(this._config?.hoverScale) || 1.06) : 1.0;
                    const dur = Number(this._config?.springDurationMs) || 190;
                    this._animateScale(rec, target, Clutter.AnimationMode.EASE_OUT_BACK, dur);
                }
                return Clutter.EVENT_PROPAGATE;
            }));
        }

        rec.signals.push(actor.connect('notify::mapped', () => {
            if (!rec.destroyed && !rec.cleaning && !actor.mapped)
                this._resetInteraction(rec);
        }));

        rec.signals.push(actor.connect('destroy', () => {
            this._cleanupRecord(rec, true);
        }));

        this._bindings.set(actor, rec);
    }

    _resetInteraction(rec) {
        this._cancelCooldown(rec);
        rec.hovered = false;
        rec.pressed = false;
        rec.actor.remove_style_class_name?.('lgs-hovered');
        rec.actor.remove_style_class_name?.('lgs-pressed');
        if (rec.motionId) {
            rec.actor.disconnect(rec.motionId);
            rec.motionId = 0;
        }
        if (rec.scalable) {
            rec.actor.remove_transition('scale-x');
            rec.actor.remove_transition('scale-y');
            rec.actor.scale_x = 1;
            rec.actor.scale_y = 1;
        }
        if (rec.kind === 'dock-bg')
            this._onDockHoverChanged?.(false);
        this._detachEffect(rec);
    }

    _cleanupRecord(rec, destroyed = false) {
        if (destroyed) rec.destroyed = true;
        if (rec.cleaning) return;
        rec.cleaning = true;
        this._bindings.delete(rec.actor);
        this._cancelCooldown(rec);
        if (!destroyed) {
            this._resetInteraction(rec);
            for (const id of rec.signals) {
                try {
                    rec.actor.disconnect(id);
                } catch (_e) {
                    // Ignore
                }
            }
            if (rec.motionId) {
                try {
                    rec.actor.disconnect(rec.motionId);
                } catch (_e) {
                    // Ignore
                }
            }
            this._removeClasses(rec);
            if (rec.scalable) {
                rec.actor.scale_x = 1.0;
                rec.actor.scale_y = 1.0;
                if (rec.savedPivot)
                    rec.actor.pivot_point = rec.savedPivot;
            }
            this._detachEffect(rec);
        } else {
            const effect = rec.effect;
            rec.effect = null;
            effect?.destroy();
        }
        this._cancelCooldown(rec);
        rec.motionId = 0;
        rec.signals = [];
        this._bindings.delete(rec.actor);
    }

    _unbindActor(actor) {
        const rec = this._bindings.get(actor);
        if (rec)
            this._cleanupRecord(rec, false);
    }

    _watchContainerFuture(container, onChild) {
        if (!container || this._watchedContainers.has(container))
            return;

        const addId = container.connect('child-added', (_c, child) => onChild(child));
        const destroyId = container.connect('destroy', () => {
            this._watchedContainers.delete(container);
        });
        this._watchedContainers.set(container, [addId, destroyId]);
    }

    _watchContainer(container, onChild) {
        if (!container)
            return;
        for (const child of container.get_children())
            onChild(child);
        this._watchContainerFuture(container, onChild);
    }

    _scanAll() {
        if (!this._config || this._effectiveMode === 'paused')
            return;

        this._watchPanelMenus();
        this._bindOverview();

        for (const child of Main.uiGroup.get_children())
            this._handleUiGroupChild(child);

        if (Main.messageTray?._bannerBin) {
            for (const child of Main.messageTray._bannerBin.get_children())
                this._bindBannerCandidate(child);
        }

        if (this._config.applyTopBar && Main.panel)
            this._bindTopBar();
        else
            this._unbindTopBar();
    }

    _bindTopBar() {
        this._bindInteractive(Main.panel, 'panel', {
            interactive: false,
            scalable: false,
        });

        const panelRec = this._bindings.get(Main.panel);
        if (panelRec && !panelRec.dblClickHooked) {
            panelRec.dblClickHooked = true;
            panelRec.lastClickMs = 0;
            panelRec.signals.push(Main.panel.connect('button-press-event', (_actor, event) => {
                if (event.get_button() !== Clutter.BUTTON_PRIMARY)
                    return Clutter.EVENT_PROPAGATE;
                const hit = global.stage.get_event_actor(event);
                if (hit !== Main.panel && hit !== Main.panel._leftBox &&
                    hit !== Main.panel._centerBox && hit !== Main.panel._rightBox) {
                    return Clutter.EVENT_PROPAGATE;
                }
                const rawCount = typeof event.get_click_count === 'function' ? event.get_click_count() : 0;
                const nowMs = Number(event.get_time?.() || 0) || Math.floor(GLib.get_monotonic_time() / 1000);
                if (rawCount >= 2 || (panelRec.lastClickMs > 0 && nowMs >= panelRec.lastClickMs &&
                        (nowMs - panelRec.lastClickMs) <= 380)) {
                    panelRec.lastClickMs = 0;
                    this._onPanelDoubleClick?.();
                    return Clutter.EVENT_STOP;
                }
                panelRec.lastClickMs = nowMs;
                return Clutter.EVENT_PROPAGATE;
            }));
        }

        const boxes = [Main.panel._leftBox, Main.panel._centerBox, Main.panel._rightBox].filter(Boolean);
        for (const box of boxes) {
            if (this._config.topBarTouchLiquid) {
                for (const child of box.get_children())
                    this._bindPanelButtonCandidate(child);
            }
            this._watchContainerFuture(box, child => {
                this._watchPanelMenus();
                if (this._config?.applyTopBar && this._config?.topBarTouchLiquid)
                    this._bindPanelButtonCandidate(child);
            });
        }
    }

    _bindPanelButtonCandidate(actor) {
        if (!actor || !this._config?.applyTopBar || !this._config?.topBarTouchLiquid)
            return;
        const stack = [actor];
        while (stack.length > 0) {
            const cur = stack.pop();
            if (cur.has_style_class_name?.('panel-button') && cur.reactive) {
                this._bindInteractive(cur, 'panel-btn', { interactive: true, scalable: true });
                continue;
            }
            for (const c of cur.get_children?.() ?? [])
                stack.push(c);
        }
    }

    _unbindTopBar() {
        if (Main.panel)
            this._unbindActor(Main.panel);
        for (const rec of [...this._bindings.values()]) {
            if (rec.kind === 'panel-btn')
                this._unbindActor(rec.actor);
        }
    }

    _handleUiGroupChild(actor) {
        if (!actor || !this._config || this._effectiveMode === 'paused')
            return;

        if (['popup-menu', 'popup-menu-boxpointer', 'modal-dialog'].some(cls => actor.has_style_class_name?.(cls)))
            this._watchPopup(actor);

        if (this._config?.applySystemOsds) {
            if (actor.has_style_class_name?.('osd-window'))
                this._bindInteractive(actor, 'system-osd', { interactive: false, scalable: false });
            else if (actor.has_style_class_name?.('switcher-popup') ||
                actor.has_style_class_name?.('workspace-switcher') ||
                actor.has_style_class_name?.('modal-dialog')) {
                this._bindInteractive(actor, 'system-switcher', { interactive: true, scalable: false });
            }
        }

        if (this._overviewVisible && this._config?.applyOverviewGlass && actor.has_style_class_name?.('app-folder-dialog'))
            this._bindInteractive(actor, 'overview-folder', { interactive: true, scalable: true, overview: true });

        if (actor.get_name?.() === 'dashtodockContainer') {
            this._dockContainer = actor;
            this._tryBindDock(actor);
        } else if (actor.has_style_class_name?.('dhp-popup')) {
            this._previewPopup = actor;
            this._bindPreviewPopup(actor);
        }
    }

    _tryBindDock(container) {
        if (this._retryContainer !== container) {
            this._retryContainer = container;
            this._dockRetries = 0;
        }
        const slider = container._slider;
        const contentParent = slider?.get_child?.();
        const dash = contentParent?.get_children?.().find(c => c.get_name?.() === 'dash');
        const bg = dash?._background;
        const box = dash?._box;

        if (!dash || !bg) {
            if (!this._rescanTimerId && this._dockRetries < 4) {
                this._rescanTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250 * 2 ** this._dockRetries++, () => {
                    this._rescanTimerId = 0;
                    if (this._dockContainer)
                        this._tryBindDock(this._dockContainer);
                    return GLib.SOURCE_REMOVE;
                });
            }
            return;
        }

        this._dockRetries = 0;
        if (this._rescanTimerId) {
            GLib.source_remove(this._rescanTimerId);
            this._rescanTimerId = 0;
        }
        this._dockActor = dash;
        this._dockBg = bg;

        if (this._config?.applyDock)
            this._bindInteractive(bg, 'dock-bg', { interactive: true, scalable: false });

        if (box && this._config?.applyDockIcons) {
            this._watchContainer(box, child => {
                const iconTarget = child.child ?? child;
                if (iconTarget?.reactive)
                    this._bindInteractive(iconTarget, 'dock-icon', { interactive: true, scalable: true });
            });
        }

        const showApps = dash._showAppsIcon?.toggleButton ?? dash._showAppsIcon;
        if (showApps && this._config?.applyDockIcons)
            this._bindInteractive(showApps, 'dock-icon', { interactive: true, scalable: true });

        this._emitStats();
    }

    _bindPreviewPopup(popup) {
        if (!this._config?.applyDockPreview)
            return;
        this._bindInteractive(popup, 'preview-popup', { interactive: true, scalable: false });

        const stack = [popup];
        while (stack.length > 0) {
            const cur = stack.pop();
            if (cur.has_style_class_name?.('dhp-cards')) {
                this._watchContainer(cur, card => {
                    if (card.has_style_class_name?.('dhp-card'))
                        this._bindInteractive(card, 'preview-card', { interactive: true, scalable: true });
                });
            }
            for (const child of cur.get_children?.() ?? [])
                stack.push(child);
        }
        this._emitStats();
    }

    _bindBannerCandidate(actor) {
        if (!actor || !this._config?.applyNotifications)
            return;
        const target = actor._delegate?.box ?? actor;
        if (target.has_style_class_name?.('notification-banner') || target.has_style_class_name?.('message'))
            this._bindInteractive(target, 'notification', { interactive: true, scalable: true });
        else {
            const stack = [actor];
            while (stack.length > 0) {
                const cur = stack.pop();
                if (cur.has_style_class_name?.('notification-banner') || cur.has_style_class_name?.('message')) {
                    this._bindInteractive(cur, 'notification', { interactive: true, scalable: true });
                    break;
                }
                for (const c of cur.get_children?.() ?? [])
                    stack.push(c);
            }
        }
    }

    _unwatchMenu(menu) {
        const entry=this._watchedMenus.get(menu);
        if(!entry)return;
        this._watchedMenus.delete(menu);
        for(const [object,id] of entry)try{object.disconnect(id);}catch{}
    }

    _watchPanelMenus() {
        const live=new Set(Object.values(Main.panel.statusArea).map(i=>i?.menu).filter(m=>m?.connect));
        for(const menu of this._watchedMenus.keys())if(!live.has(menu))this._unwatchMenu(menu);
        for(const menu of live){
            if(!this._watchedMenus.has(menu)){
                const signals=[];this._watchedMenus.set(menu,signals);
                try{
                    signals.push([menu,menu.connect('open-state-changed',(_menu,isOpen)=>{
                        if(!this._watchedMenus.has(menu))return;
                        if(isOpen)this._bindPopupMenu(menu.box||menu.actor);
                        else this._resetTree(menu.box||menu.actor);
                    })]);
                    const actor=menu.actor??menu.box;
                    if(actor?.connect)signals.push([actor,actor.connect('destroy',()=>this._unwatchMenu(menu))]);
                }catch{this._unwatchMenu(menu);continue;}
            }
            if(menu.isOpen)this._bindPopupMenu(menu.box||menu.actor);
        }
    }

    _walk(root, visit) {
        if (!root)
            return;
        const stack = [root];
        while (stack.length) {
            const actor = stack.pop();
            visit(actor);
            stack.push(...(actor.get_children?.() ?? []));
        }
    }

    _resetTree(root) {
        this._walk(root, actor => {
            const rec = this._bindings.get(actor);
            if (rec)
                this._resetInteraction(rec);
        });
    }

    _watchPopup(actor) {
        if (!this._popupWatches.has(actor)) {
            const mapId = actor.connect('notify::mapped', () => {
                if (actor.mapped) {
                    this._bindPopupMenu(actor);
                    this._bindOverview();
                } else {
                    this._resetTree(actor);
                }
            });
            const destroyId = actor.connect('destroy', () => this._popupWatches.delete(actor));
            this._popupWatches.set(actor, [mapId, destroyId]);
        }
        if (actor.mapped)
            this._bindPopupMenu(actor);
    }

    _bindPopupMenu(root) {
        if (!this._config || this._effectiveMode === 'paused')
            return;
        this._walk(root, actor => {
            const has = cls => actor.has_style_class_name?.(cls);
            if (has('popup-menu-content') || has('datemenu-popover') || has('quick-settings'))
                this._bindInteractive(actor, 'popover');
            else if (has('message'))
                this._bindInteractive(actor, 'notif-center-card');
            else if (has('quick-toggle') || has('quick-menu-toggle') || has('icon-button'))
                this._bindInteractive(actor, 'qs-toggle', { scalable: true });
            else if (['popup-menu-item', 'events-button', 'world-clocks-button', 'weather-button'].some(has))
                this._bindInteractive(actor, 'menu-item');

            const isMenuContainer = (
                has('popup-menu-section')
                || has('popup-menu-content')
                || has('quick-settings-grid')
                || actor instanceof St.BoxLayout
                || actor instanceof St.ScrollView
                || actor instanceof St.Widget
                || actor instanceof Clutter.Actor
            ) && !(
                actor instanceof St.Label
                || actor instanceof St.Icon
                || actor instanceof St.Button
                || ['popup-menu-item', 'events-button', 'world-clocks-button', 'weather-button', 'message', 'quick-toggle', 'quick-menu-toggle', 'icon-button'].some(has)
            );
            if (isMenuContainer)
                this._watchContainerFuture(actor, child => this._bindPopupMenu(child));
        });
        this._emitStats();
    }

    _bindOverview() {
        if (!this._overviewVisible || !this._config?.applyOverviewGlass || this._effectiveMode === 'paused')
            return;
        const bind = actor => {
            if (actor.has_style_class_name?.('search-entry'))
                this._bindInteractive(actor, 'overview-search', { interactive: true, scalable: false, overview: true });
            if (actor.has_style_class_name?.('app-folder') || actor.has_style_class_name?.('app-folder-dialog'))
                this._bindInteractive(actor, 'overview-folder', { interactive: true, scalable: true, overview: true });
        };
        this._bindInteractive(Main.overview.searchEntry, 'overview-search', { interactive: true, scalable: false, overview: true });
        this._walk(Main.overview._overview, bind);
        const appDisplay = Main.overview._overview?._controls?._appDisplay;
        if (appDisplay) {
            this._walk(appDisplay, bind);
            this._watchContainer(appDisplay, child => {
                if (this._overviewVisible && this._config?.applyOverviewGlass)
                    this._walk(child, bind);
            });
        }
        // Folder dialogs may be reparented into uiGroup.
        this._walk(Main.uiGroup, actor => {
            if (actor.has_style_class_name?.('app-folder-dialog'))
                bind(actor);
        });
        const dash = Main.overview.dash;
        if (dash?._background && dash._background !== this._dockBg) {
            this._bindInteractive(dash._background, 'dock-bg', { overview: true });
            this._walk(dash._box, actor => {
                if (actor.reactive && (actor.has_style_class_name?.('app-well-app') || actor.has_style_class_name?.('show-apps')))
                    this._bindInteractive(actor, 'dock-icon', { scalable: true, overview: true });
            });
            this._bindInteractive(dash._showAppsIcon?.toggleButton ?? dash._showAppsIcon,
                'dock-icon', { scalable: true, overview: true });
        }
        this._emitStats();
    }

    _shouldPanelFloat() {
        if (!this._config || this._config.topBarStyle !== 'floating-pill')
            return false;
        if (this._config.topBarSmartAdaptive)
            return !this._hasMaximizedPrimary && !this._overviewVisible;
        return true;
    }

    _refreshPanelClass() {
        const panelRec = Main.panel ? this._bindings.get(Main.panel) : null;
        if (panelRec)
            this._applyClasses(panelRec);
    }

    _syncWindowWatches() {
        const needWindows = Boolean(this._config?.topBarSmartAdaptive);
        if (!needWindows) {
            this._clearWindowWatches();
            if (this._hasMaximizedPrimary) {
                this._hasMaximizedPrimary = false;
                this._refreshPanelClass();
            }
            return;
        }
        for (const actor of global.get_window_actors?.() ?? []) {
            if (actor.meta_window)
                this._watchMetaWindow(actor.meta_window);
        }
        this._recomputeMaximizedState();
    }

    _watchMetaWindow(win) {
        if (!win || this._windowWatches.has(win) || !this._config?.topBarSmartAdaptive)
            return;
        const onChange = () => this._recomputeMaximizedState();
        const ids = [
            win.connect('notify::maximized-horizontally', onChange),
            win.connect('notify::maximized-vertically', onChange),
            win.connect('notify::minimized', onChange),
            win.connect('notify::fullscreen', onChange),
            win.connect('workspace-changed', onChange),
            win.connect('unmanaged', () => {
                this._unwatchMetaWindow(win);
                this._recomputeMaximizedState();
            }),
        ];
        this._windowWatches.set(win, ids);
    }

    _unwatchMetaWindow(win) {
        const ids = this._windowWatches.get(win);
        if (!ids)
            return;
        this._windowWatches.delete(win);
        for (const id of ids) {
            try {
                win.disconnect(id);
            } catch (_e) {
                // ignore
            }
        }
    }

    _clearWindowWatches() {
        for (const win of [...this._windowWatches.keys()])
            this._unwatchMetaWindow(win);
    }

    _recomputeMaximizedState() {
        if (!this._config?.topBarSmartAdaptive) {
            if (this._hasMaximizedPrimary) {
                this._hasMaximizedPrimary = false;
                this._refreshPanelClass();
            }
            return;
        }
        const activeWs = global.workspace_manager?.get_active_workspace?.() ?? null;
        const primaryIdx = Main.layoutManager?.primaryIndex ?? 0;
        let hasMax = false;
        for (const win of this._windowWatches.keys()) {
            if (win.minimized || win.window_type !== Meta.WindowType.NORMAL)
                continue;
            if (!win.is_on_all_workspaces?.() && activeWs && win.get_workspace?.() !== activeWs)
                continue;
            if (win.get_monitor?.() !== primaryIdx)
                continue;
            if (win.maximized_horizontally || win.maximized_vertically || win.is_fullscreen?.()) {
                hasMax = true;
                break;
            }
        }
        if (hasMax !== this._hasMaximizedPrimary) {
            this._hasMaximizedPrimary = hasMax;
            this._refreshPanelClass();
        }
    }

    _clearFocusWinSignals() {
        if (this._focusWin) {
            for (const id of this._focusWinSignals) {
                try {
                    this._focusWin.disconnect(id);
                } catch (_e) {
                    // ignore
                }
            }
        }
        this._focusWin = null;
        this._focusWinSignals = [];
    }

    _syncFocusRing() {
        const want = Boolean(
            this._config?.applyFocusBorder &&
            this._effectiveMode !== 'paused' &&
            !this._overviewVisible,
        );
        if (!want) {
            this._clearFocusWinSignals();
            if (this._focusRing)
                this._focusRing.visible = false;
            return;
        }
        const win = global.display?.get_focus_window?.() ?? null;
        if (!win || win.minimized || win.is_fullscreen?.() || win.window_type !== Meta.WindowType.NORMAL) {
            this._clearFocusWinSignals();
            if (this._focusRing)
                this._focusRing.visible = false;
            return;
        }
        if (!this._focusRing) {
            this._focusRing = new St.Widget({
                style_class: 'lgs-focus-ring',
                reactive: false,
                visible: false,
            });
            Main.uiGroup.add_child(this._focusRing);
            const panelBox = Main.layoutManager?.panelBox;
            if (panelBox?.get_parent?.() === Main.uiGroup)
                Main.uiGroup.set_child_below_sibling(this._focusRing, panelBox);
        }
        if (this._focusWin !== win) {
            this._clearFocusWinSignals();
            this._focusWin = win;
            const onGeom = () => this._positionFocusRing();
            this._focusWinSignals.push(
                win.connect('position-changed', onGeom),
                win.connect('size-changed', onGeom),
                win.connect('notify::minimized', () => this._syncFocusRing()),
                win.connect('notify::fullscreen', () => this._syncFocusRing()),
                win.connect('unmanaged', () => this._syncFocusRing()),
            );
        }
        this._positionFocusRing();
    }

    _positionFocusRing() {
        if (!this._focusRing || !this._focusWin)
            return;
        const rect = this._focusWin.get_frame_rect?.();
        if (!rect || rect.width <= 0 || rect.height <= 0) {
            this._focusRing.visible = false;
            return;
        }
        this._focusRing.set_position(rect.x, rect.y);
        this._focusRing.set_size(rect.width, rect.height);
        this._focusRing.visible = true;
    }

    clearBindings() {
        for (const rec of [...this._bindings.values()])
            this._cleanupRecord(rec, false);
        this._bindings.clear();
        this._emitStats();
    }

    destroy() {
        if (this._rescanTimerId) {
            GLib.source_remove(this._rescanTimerId);
            this._rescanTimerId = 0;
        }
        this._clearWindowWatches();
        this._clearFocusWinSignals();
        if (this._focusRing) {
            this._focusRing.destroy();
            this._focusRing = null;
        }
        for (const [obj, id] of this._globalSignals) {
            try {
                obj.disconnect(id);
            } catch (_e) {
                // Ignore
            }
        }
        this._globalSignals = [];

        for (const [container, ids] of this._watchedContainers.entries()) {
            for (const id of ids) {
                try {
                    container.disconnect(id);
                } catch (_e) {
                    // Ignore
                }
            }
        }
        this._watchedContainers.clear();
        for (const [actor, ids] of this._popupWatches) {
            for (const id of ids)try{actor.disconnect(id);}catch{}
        }
        this._popupWatches.clear();
        for(const menu of this._watchedMenus.keys())this._unwatchMenu(menu);

        this.clearBindings();
        this._retryContainer = null;
        this._dockContainer = null;
        this._dockActor = null;
        this._dockBg = null;
        this._previewPopup = null;
    }
}
