import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { LiquidLensOverlayEffect } from '../effects/liquidLensEffect.js';
import { parseRgbaColor, resolveShimmerColors } from '../shared/presets.js';
import { computePillGlowCss, formatMs } from './islandLogic.js';

const PROGRESS_MS = 1000;

export class IslandView {
    constructor(callbacks = {}) {
        this._callbacks = callbacks;
        this._config = {};
        this._effectiveMode = 'touch-only';
        this._activity = null;
        this._totalCount = 0;
        this._currentIndex = 0;
        this._unreadNotifCount = 0;
        this._position = null;
        this._expanded = false;
        this._draggingProgress = false;
        this._scrubFrac = 0;
        this._scrubTarget = null;
        this._lastRendered = {};

        try {
            this._ifaceSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        } catch (_e) {
            this._ifaceSettings = null;
        }

        this._progressTimerId = 0;
        this._stageEventId = 0;
        this._eventTarget = null;
        this._modalGrab = null;
        this._lensEffect = null;

        this._buildCompactPill();
        this._buildExpandedCard();
    }

    get isExpanded() {
        return this._expanded;
    }

    _isDarkScheme() {
        try {
            return this._ifaceSettings?.get_string('color-scheme') === 'prefer-dark';
        } catch (_e) {
            return true;
        }
    }

    _buildCompactPill() {
        this._pillRoot = new St.BoxLayout({
            style_class: 'ls-island-pill',
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._smCover = new St.Widget({
            style_class: 'ls-island-cover-sm',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._smFallbackIcon = new St.Icon({
            icon_name: 'audio-x-generic-symbolic',
            icon_size: 13,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._smCoverWrap = new St.Bin({
            y_align: Clutter.ActorAlign.CENTER,
            child: this._smFallbackIcon,
        });

        this._pillLabel = new St.Label({
            text: '',
            style_class: 'ls-island-pill-label',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._pillLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        this._unreadBadge = new St.Label({
            text: '',
            style_class: 'ls-island-unread-badge',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });

        this._statusDot = new St.Widget({
            style_class: 'ls-island-status-dot',
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._pillRoot.add_child(this._smCoverWrap);
        this._pillRoot.add_child(this._pillLabel);
        this._pillRoot.add_child(this._unreadBadge);
        this._pillRoot.add_child(this._statusDot);

        this._button = new St.Button({
            style_class: 'ls-island-btn',
            reactive: true,
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
            child: this._pillRoot,
        });

        this._button.connect('button-press-event', (_actor, event) => {
            const btn = event.get_button();
            if (btn === Clutter.BUTTON_MIDDLE) {
                this._callbacks.onTogglePlay?.();
                return Clutter.EVENT_STOP;
            }
            if (btn === Clutter.BUTTON_SECONDARY) {
                this._callbacks.onRaiseApp?.();
                return Clutter.EVENT_STOP;
            }
            if (btn === Clutter.BUTTON_PRIMARY) {
                if (this._expanded)
                    this.collapse(false);
                else
                    this.expand();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });

        this._container = new St.Bin({
            visible: false,
            y_align: Clutter.ActorAlign.CENTER,
            child: this._button,
        });
    }

    _buildExpandedCard() {
        this._islandCard = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            reactive: true,
            visible: false,
            style_class: 'ls-island-card',
        });

        const header = new St.BoxLayout({
            style_class: 'ls-island-header',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._lgCover = new St.Widget({
            style_class: 'ls-island-art-lg',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._lgFallbackIcon = new St.Icon({
            icon_name: 'audio-x-generic-symbolic',
            icon_size: 26,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._lgCoverWrap = new St.Bin({
            style_class: 'ls-island-art-lg',
            y_align: Clutter.ActorAlign.CENTER,
            child: this._lgFallbackIcon,
        });

        const meta = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'ls-island-meta',
        });
        this._cardTitle = new St.Label({
            text: 'Liquid Shell',
            style_class: 'ls-island-title',
        });
        this._cardTitle.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        this._cardSubtitle = new St.Label({
            text: '',
            style_class: 'ls-island-subtitle',
        });
        this._cardSubtitle.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        const badgeRow = new St.BoxLayout({
            style_class: 'ls-island-badge-row',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._cardSource = new St.Label({
            text: 'Media',
            style_class: 'ls-island-source',
            x_align: Clutter.ActorAlign.START,
        });

        this._pagerBox = new St.BoxLayout({
            style_class: 'ls-island-badge-row',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        const prevActBtn = new St.Button({
            style_class: 'ls-island-pager-btn',
            child: new St.Icon({icon_name: 'go-previous-symbolic', icon_size: 12}),
            reactive: true,
            can_focus: true,
        });
        prevActBtn.connect('clicked', () => this._callbacks.onCycleActivity?.(-1));
        this._pagerLabel = new St.Label({
            text: '1/2',
            style_class: 'ls-island-pager-label',
            y_align: Clutter.ActorAlign.CENTER,
        });
        const nextActBtn = new St.Button({
            style_class: 'ls-island-pager-btn',
            child: new St.Icon({icon_name: 'go-next-symbolic', icon_size: 12}),
            reactive: true,
            can_focus: true,
        });
        nextActBtn.connect('clicked', () => this._callbacks.onCycleActivity?.(1));
        this._pagerBox.add_child(prevActBtn);
        this._pagerBox.add_child(this._pagerLabel);
        this._pagerBox.add_child(nextActBtn);

        badgeRow.add_child(this._cardSource);
        badgeRow.add_child(this._pagerBox);

        meta.add_child(this._cardTitle);
        meta.add_child(this._cardSubtitle);
        meta.add_child(badgeRow);

        const openIcon = new St.Icon({icon_name: 'window-new-symbolic', icon_size: 14});
        const openBtn = new St.Button({
            style_class: 'ls-island-open-btn',
            child: openIcon,
            reactive: true,
            can_focus: true,
            y_align: Clutter.ActorAlign.START,
        });
        openBtn.connect('clicked', () => {
            this._callbacks.onRaiseApp?.();
            this.collapse(false);
        });
        this._openBtn = openBtn;

        header.add_child(this._lgCoverWrap);
        header.add_child(meta);
        header.add_child(openBtn);

        this._bodyLabel = new St.Label({
            text: '',
            style_class: 'ls-island-body',
            visible: false,
        });
        this._bodyLabel.clutter_text.line_wrap = true;
        this._bodyLabel.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        this._bodyLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        this._lyricBox = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-lyric-box',
            visible: false,
        });
        this._cardCurLyric = new St.Label({
            text: '',
            style_class: 'ls-island-lyric-cur',
        });
        this._cardCurLyric.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._cardNextLyric = new St.Label({
            text: '',
            style_class: 'ls-island-lyric-next',
        });
        this._cardNextLyric.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._lyricBox.add_child(this._cardCurLyric);
        this._lyricBox.add_child(this._cardNextLyric);

        // Interactive click & drag progress scrubber (supports durationMs or determinate progress)
        this._progressWrap = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-progress-wrap',
            visible: false,
        });
        this._progressHit = new St.Widget({
            layout_manager: new Clutter.FixedLayout(),
            style_class: 'ls-island-progress-hit',
            reactive: true,
            track_hover: true,
            x_expand: true,
        });
        this._progressTrack = new St.Widget({
            style_class: 'ls-island-progress-bg',
        });
        this._progressFill = new St.Widget({
            style_class: 'ls-island-progress-fg',
        });
        this._progressFill.set_width(0);
        this._progressTrack.add_child(this._progressFill);

        this._progressKnob = new St.Widget({
            style_class: 'ls-island-progress-knob',
            visible: false,
        });

        this._progressHit.add_child(this._progressTrack);
        this._progressHit.add_child(this._progressKnob);
        this._progressHit.connect('notify::width', () => this._syncTrackLayout());
        this._progressHit.connect('notify::hover', () => this._syncKnobVisibility());
        this._progressHit.connect('button-press-event', (_actor, event) => {
            if (event.get_button() !== Clutter.BUTTON_PRIMARY)
                return Clutter.EVENT_PROPAGATE;
            if (!this._activity || !(this._activity.durationMs > 0) || this._activity.canSeek === false)
                return Clutter.EVENT_PROPAGATE;
            this._draggingProgress = true;
            this._scrubTarget = {
                busName: this._activity.busName || '',
                trackId: this._activity.trackId || '',
            };
            this._syncKnobVisibility();
            const [ex] = event.get_coords();
            this._updateScrubFromStageX(ex);
            return Clutter.EVENT_STOP;
        });

        const timeRow = new St.BoxLayout({style_class: 'ls-island-time-row'});
        this._timeCurLabel = new St.Label({text: '00:00', x_expand: true});
        this._timeDurLabel = new St.Label({text: '00:00'});
        timeRow.add_child(this._timeCurLabel);
        timeRow.add_child(this._timeDurLabel);
        this._timeRow = timeRow;

        this._progressWrap.add_child(this._progressHit);
        this._progressWrap.add_child(timeRow);

        this._controlsBox = new St.BoxLayout({
            style_class: 'ls-island-controls',
            x_align: Clutter.ActorAlign.CENTER,
        });
        const makeCtrlBtn = (iconName, handler, extraClass, iconSize = 16) => {
            const icon = new St.Icon({icon_name: iconName, icon_size: iconSize});
            const btn = new St.Button({
                style_class: extraClass,
                child: icon,
                reactive: true,
                can_focus: true,
            });
            btn.connect('clicked', handler);
            return [btn, icon];
        };

        const [prevBtn] = makeCtrlBtn(
            'media-skip-backward-symbolic',
            () => this._callbacks.onPrevious?.(),
            'ls-island-ctrl-btn',
        );
        const [playBtn, playIcon] = makeCtrlBtn(
            'media-playback-start-symbolic',
            () => this._callbacks.onTogglePlay?.(),
            'ls-island-ctrl-primary',
            18,
        );
        const [nextBtn] = makeCtrlBtn(
            'media-skip-forward-symbolic',
            () => this._callbacks.onNext?.(),
            'ls-island-ctrl-btn',
        );

        this._playBtn = playBtn;
        this._playIcon = playIcon;
        this._controlsBox.add_child(prevBtn);
        this._controlsBox.add_child(playBtn);
        this._controlsBox.add_child(nextBtn);

        // Action row for notifications & custom D-Bus Live Activities
        this._actionsBox = new St.BoxLayout({
            style_class: 'ls-island-actions-row',
            x_align: Clutter.ActorAlign.END,
            visible: false,
        });

        this._islandCard.add_child(header);
        this._islandCard.add_child(this._bodyLabel);
        this._islandCard.add_child(this._lyricBox);
        this._islandCard.add_child(this._progressWrap);
        this._islandCard.add_child(this._controlsBox);
        this._islandCard.add_child(this._actionsBox);

        Main.layoutManager.addTopChrome(this._islandCard, {
            affectsStruts: false,
            trackFullscreen: true,
        });
    }

    _syncTrackLayout() {
        const w = Math.max(40, Math.round(this._progressHit?.get_width() || 340));
        this._progressTrack?.set_size(w, 5);
        this._progressTrack?.set_position(0, 6);
        this._updateProgressUi();
    }

    _syncKnobVisibility() {
        if (!this._progressKnob)
            return;
        const canSeek = Boolean(this._activity && this._activity.durationMs > 0 && this._activity.canSeek !== false);
        this._progressKnob.visible = canSeek && (this._draggingProgress || Boolean(this._progressHit?.hover));
    }

    _updateScrubFromStageX(stageX) {
        const [tx] = this._progressHit.get_transformed_position();
        const totalW = Math.max(40, this._progressHit.get_width() || 340);
        const frac = Math.max(0, Math.min(1, (stageX - tx) / totalW));
        this._scrubFrac = frac;
        this._applyProgressVisuals(frac, Math.round((this._activity?.durationMs || 0) * frac), true);
    }

    _finishScrub() {
        if (!this._draggingProgress)
            return;
        const target = this._scrubTarget;
        this._draggingProgress = false;
        this._scrubTarget = null;
        this._syncKnobVisibility();
        const act = this._activity;
        const sameTarget = Boolean(
            act && target && (act.busName || '') === target.busName && (act.trackId || '') === target.trackId,
        );
        const dur = sameTarget ? (act.durationMs || 0) : 0;
        if (dur > 0) {
            const targetMs = Math.round(dur * this._scrubFrac);
            act.positionMs = targetMs;
            act.updatedAtMs = Date.now();
            this._callbacks.onSeek?.(targetMs, target.busName);
        }
    }

    _applyProgressVisuals(frac, posMs, showTime) {
        const totalW = Math.max(40, Math.round(this._progressHit?.get_width() || 340));
        this._progressTrack?.set_size(totalW, 5);
        this._progressTrack?.set_position(0, 6);
        const fillW = Math.round(totalW * frac);
        this._progressFill?.set_width(fillW);
        const knobX = Math.max(0, Math.min(totalW - 11, fillW - 5));
        this._progressKnob?.set_position(knobX, 3);
        this._timeRow.visible = Boolean(showTime);
        if (showTime) {
            const dur = this._activity?.durationMs || 0;
            this._timeCurLabel?.clutter_text.set_text(formatMs(posMs));
            this._timeDurLabel?.clutter_text.set_text(formatMs(dur));
        }
    }

    _place(position, isClockRelocated) {
        const container = this._container;
        if (!container)
            return;

        const normalized = ['center', 'center-left', 'center-right', 'left', 'right'].includes(position)
            ? position
            : 'center';

        const box = normalized === 'left'
            ? Main.panel._leftBox
            : normalized === 'right'
                ? Main.panel._rightBox
                : Main.panel._centerBox;
        if (!box)
            return;

        if (container.get_parent() !== box) {
            container.get_parent()?.remove_child(container);
            const fallbackIdx = (normalized === 'right' || normalized === 'center-left' || normalized === 'center')
                ? 0
                : box.get_n_children();
            box.insert_child_at_index(container, Math.min(fallbackIdx, box.get_n_children()));
        }

        const dateContainer = Main.panel.statusArea.dateMenu?.container ?? null;
        if (!isClockRelocated && dateContainer && dateContainer.get_parent() === box) {
            const children = box.get_children();
            const myIdx = children.indexOf(container);
            const dateIdx = children.indexOf(dateContainer);
            if ((normalized === 'center-left' || normalized === 'center') && myIdx !== dateIdx - 1)
                box.set_child_below_sibling(container, dateContainer);
            else if (normalized === 'center-right' && myIdx !== dateIdx + 1)
                box.set_child_above_sibling(container, dateContainer);
        }

        this._position = normalized;
    }

    _resolveCoverUri(activity) {
        if (activity?.coverUri)
            return activity.coverUri;
        if (activity?.coverPath && GLib.file_test(activity.coverPath, GLib.FileTest.EXISTS)) {
            try {
                return Gio.File.new_for_path(activity.coverPath).get_uri();
            } catch (_e) {
                return null;
            }
        }
        return null;
    }

    _updateMediaVisuals(activity) {
        const coverUri = this._resolveCoverUri(activity);
        const iconName = activity?.iconName || 'audio-x-generic-symbolic';
        const gicon = activity?.gicon || null;
        if (coverUri === this._lastRendered.coverUri &&
            iconName === this._lastRendered.iconName &&
            gicon === this._lastRendered.gicon)
            return;

        this._lastRendered.coverUri = coverUri;
        this._lastRendered.iconName = iconName;
        this._lastRendered.gicon = gicon;

        if (coverUri) {
            const bgCss = `background-image: url("${coverUri}");`;
            this._smCover.set_style(bgCss);
            this._lgCover.set_style(bgCss);
            this._smCoverWrap.set_child(this._smCover);
            this._lgCoverWrap.set_child(this._lgCover);
        } else {
            this._smCover.set_style('');
            this._lgCover.set_style('');
            if (gicon) {
                this._smFallbackIcon.gicon = gicon;
                this._lgFallbackIcon.gicon = gicon;
            } else {
                this._smFallbackIcon.gicon = null;
                this._lgFallbackIcon.gicon = null;
                this._smFallbackIcon.icon_name = iconName;
                this._lgFallbackIcon.icon_name = iconName;
            }
            this._smCoverWrap.set_child(this._smFallbackIcon);
            this._lgCoverWrap.set_child(this._lgFallbackIcon);
        }
    }

    _rebuildActions(activity) {
        const sig = JSON.stringify({
            kind: activity.kind,
            id: activity.id,
            notifActions: activity.notifActions || [],
            actions: activity.actions || [],
            canDismiss: Boolean(activity.canDismiss),
            unread: this._unreadNotifCount,
        });
        if (sig === this._lastRendered.actionsSig)
            return;
        this._lastRendered.actionsSig = sig;

        this._actionsBox.destroy_all_children();

        const addBtn = (label, cssClass, handler) => {
            const btn = new St.Button({
                label,
                style_class: cssClass,
                reactive: true,
                can_focus: true,
            });
            btn.connect('clicked', handler);
            this._actionsBox.add_child(btn);
        };

        let count = 0;
        if (activity.kind === 'notification') {
            addBtn('打开应用', 'ls-island-action-btn', () => {
                this._callbacks.onActivateNotification?.(activity.notifId || activity.id);
                this.collapse(false);
            });
            count++;

            for (const act of (activity.notifActions || []).slice(0, 2)) {
                addBtn(act.label, 'ls-island-action-btn', () => {
                    this._callbacks.onInvokeNotifAction?.(activity.notifId || activity.id, act.id);
                });
                count++;
            }

            addBtn('关闭', 'ls-island-action-danger', () => {
                this._callbacks.onDismissActivity?.(activity);
            });
            count++;

            if (this._unreadNotifCount > 1) {
                addBtn('清空全部', 'ls-island-action-danger', () => {
                    this._callbacks.onClearAllNotifications?.();
                    this.collapse(false);
                });
                count++;
            }
        } else {
            const actionAppId = activity.dbusAppId || activity.appId;
            for (const act of (activity.actions || []).slice(0, 3)) {
                addBtn(act.label, 'ls-island-action-btn', () => {
                    this._callbacks.onInvokeDbusAction?.(actionAppId, act.id);
                });
                count++;
            }
            if (activity.kind !== 'mpris' && activity.canDismiss) {
                addBtn('关闭', 'ls-island-action-danger', () => {
                    this._callbacks.onDismissActivity?.(activity);
                });
                count++;
            }
        }

        this._actionsBox.visible = count > 0;
    }

    _applyColorToLabel(label, hex) {
        if (!hex) {
            label.set_style('');
            label.clutter_text.set_use_markup(false);
            return;
        }
        label.set_style(`color: ${hex};`);
        label.clutter_text.set_use_markup(false);
        const [ok, coglColor] = Cogl.Color.from_string(hex);
        if (ok)
            label.clutter_text.set_color(coglColor);
    }

    _currentPositionMs(activity) {
        if (!activity)
            return 0;
        let pos = activity.positionMs || 0;
        if (activity.playing && activity.updatedAtMs > 0)
            pos += Math.max(0, Date.now() - activity.updatedAtMs);
        if (activity.durationMs > 0)
            pos = Math.min(pos, activity.durationMs);
        return Math.max(0, pos);
    }

    _updateProgressUi() {
        const act = this._activity;
        if (!act) {
            this._progressWrap.visible = false;
            return;
        }
        const dur = act.durationMs || 0;
        if (dur > 0) {
            this._progressWrap.visible = true;
            if (this._draggingProgress)
                return;
            const pos = this._currentPositionMs(act);
            const frac = Math.max(0, Math.min(1, pos / dur));
            this._applyProgressVisuals(frac, pos, true);
            return;
        }
        if (typeof act.progress === 'number' && Number.isFinite(act.progress)) {
            this._progressWrap.visible = true;
            this._applyProgressVisuals(Math.max(0, Math.min(1, act.progress)), 0, false);
            return;
        }
        this._progressWrap.visible = false;
    }

    _syncProgressTimer() {
        if (this._progressTimerId) {
            GLib.source_remove(this._progressTimerId);
            this._progressTimerId = 0;
        }
        if (!this._expanded || !this._activity?.playing || !(this._activity?.durationMs > 0))
            return;
        this._progressTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, PROGRESS_MS, () => {
            if (!this._expanded || !this._activity?.playing) {
                this._progressTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            this._updateProgressUi();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _lensParamsForCard() {
        const c = this._config || {};
        const shimmer = resolveShimmerColors(c);
        const radius = Math.min(34, Math.max(20, Number(c.cornerRadius) || 28));
        return {
            radius,
            specular: c.specularStrength ?? 0.46,
            fresnel: c.fresnelGloss ?? 0.85,
            angle: c.fresnelAngle ?? 0,
            fringing: c.rgbFringing ?? 0.14,
            tint: parseRgbaColor(c.tintColor, [1, 1, 1, 0.22]),
            edgeGlow: c.edgeGlow ?? 0.56,
            pressBoost: c.pressRefractionBoost ?? 0.35,
            shimmerMode: shimmer.mode,
            shimmerPrimary: shimmer.primary,
            shimmerSecondary: shimmer.secondary,
            shimmerIntensity: shimmer.intensity,
            sweepWidth: c.shimmerBandWidth ?? 0.28,
        };
    }

    _attachExpandEffects() {
        this._detachExpandEffects();
        if (this._config?.islandGlassRefraction === false)
            return;
        if (this._effectiveMode === 'eco-css' || this._effectiveMode === 'paused')
            return;

        try {
            const blur = new Shell.BlurEffect({
                mode: Shell.BlurMode.BACKGROUND,
                radius: Math.max(12, Math.min(36, (Number(this._config?.blurRadius) || 8) + 18)),
                brightness: 0.92,
            });
            this._islandCard.add_effect_with_name('ls-island-blur', blur);
        } catch (_e) {
            // CSS-only Liquid Glass fallback
        }

        try {
            const lens = new LiquidLensOverlayEffect(this._lensParamsForCard());
            lens.setDurationMs(this._config?.springDurationMs ?? 190);
            this._islandCard.add_effect_with_name('ls-island-lens', lens);
            lens.setHoverTarget(true);
            if (this._config?.shimmerSweepOnTouch)
                lens.triggerSweep(this._config?.shimmerSweepDurationMs ?? 380);
            this._lensEffect = lens;
        } catch (_e) {
            this._lensEffect = null;
        }
    }

    _detachExpandEffects() {
        if (this._lensEffect) {
            try {
                this._lensEffect.destroy();
            } catch (_e) {
                // ignore
            }
            this._lensEffect = null;
        }
        try {
            if (this._islandCard?.get_effect('ls-island-lens'))
                this._islandCard.remove_effect_by_name('ls-island-lens');
        } catch (_e) {
            // ignore
        }
        try {
            if (this._islandCard?.get_effect('ls-island-blur'))
                this._islandCard.remove_effect_by_name('ls-island-blur');
        } catch (_e) {
            // ignore
        }
    }

    _acquireModal() {
        if (this._modalGrab || !this._islandCard)
            return;
        try {
            this._modalGrab = Main.pushModal(this._islandCard, {
                actionMode: Shell.ActionMode.POPUP,
            });
        } catch (_e) {
            this._modalGrab = null;
        }
    }

    _releaseModal() {
        const grab = this._modalGrab;
        this._modalGrab = null;
        if (grab) {
            try {
                Main.popModal(grab);
            } catch (_e) {
                // ignore
            }
        }
    }

    _connectStageEvents() {
        if (this._stageEventId)
            return;
        const target = this._modalGrab ? this._islandCard : global.stage;
        this._eventTarget = target;
        this._stageEventId = target.connect('captured-event', (_actor, event) => {
            if (!this._expanded)
                return Clutter.EVENT_PROPAGATE;

            const type = event.type();
            if (type === Clutter.EventType.KEY_PRESS && event.get_key_symbol() === Clutter.KEY_Escape) {
                this.collapse(false);
                return Clutter.EVENT_STOP;
            }

            if (this._draggingProgress) {
                if (type === Clutter.EventType.MOTION || type === Clutter.EventType.TOUCH_UPDATE) {
                    const [ex] = event.get_coords();
                    this._updateScrubFromStageX(ex);
                    return Clutter.EVENT_STOP;
                }
                if (type === Clutter.EventType.BUTTON_RELEASE || type === Clutter.EventType.TOUCH_END) {
                    this._finishScrub();
                    return Clutter.EVENT_STOP;
                }
                return Clutter.EVENT_PROPAGATE;
            }

            if (type === Clutter.EventType.BUTTON_PRESS || type === Clutter.EventType.TOUCH_BEGIN) {
                const targetActor = global.stage.get_event_actor(event);
                if (!this._islandCard.contains(targetActor)) {
                    this.collapse(false);
                    return Clutter.EVENT_STOP;
                }
            }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    render({config, effectiveMode, activity, totalCount, currentIndex, unreadNotifCount, isClockRelocated}) {
        if (this._draggingProgress && this._scrubTarget) {
            const sameTarget = Boolean(
                activity &&
                (activity.busName || '') === this._scrubTarget.busName &&
                (activity.trackId || '') === this._scrubTarget.trackId,
            );
            if (!sameTarget) {
                this._draggingProgress = false;
                this._scrubTarget = null;
                this._syncKnobVisibility();
            }
        }
        this._config = config || {};
        this._effectiveMode = effectiveMode || 'touch-only';
        this._activity = activity || null;
        this._totalCount = totalCount || 0;
        this._currentIndex = currentIndex || 0;
        this._unreadNotifCount = unreadNotifCount || 0;

        if (!this._config.islandEnabled || !this._activity) {
            if (this._expanded)
                this.collapse(true);
            if (this._container)
                this._container.visible = false;
            return;
        }

        this._place(this._config.islandPosition, isClockRelocated);

        const last = this._lastRendered;
        const followAccent = this._config.islandFollowAccent !== false;
        const accent = (followAccent && this._activity.accentHex) ? this._activity.accentHex : '#57D7E8';
        const isDark = this._isDarkScheme();

        const pillText = this._activity.lyric || this._activity.title || 'Liquid Shell';
        if (last.pillText !== pillText) {
            last.pillText = pillText;
            this._pillLabel.clutter_text.set_text(pillText);
        }

        const wantGlow = Boolean(this._activity.playing && this._config.islandPillGlow !== false);
        const pillGlowCss = wantGlow ? computePillGlowCss(accent, isDark) : '';
        if (last.pillGlowCss !== pillGlowCss) {
            last.pillGlowCss = pillGlowCss;
            this._pillRoot.set_style(pillGlowCss);
        }

        const showUnreadBadge = this._unreadNotifCount > 0 && this._activity.kind !== 'notification';
        this._unreadBadge.visible = showUnreadBadge;
        if (showUnreadBadge) {
            const badgeText = this._unreadNotifCount > 9 ? '9+' : String(this._unreadNotifCount);
            if (last.unreadText !== badgeText) {
                last.unreadText = badgeText;
                this._unreadBadge.clutter_text.set_text(badgeText);
            }
        }

        if (last.accent !== accent || last.followAccent !== followAccent) {
            last.accent = accent;
            last.followAccent = followAccent;
            if (followAccent && this._activity.accentHex) {
                this._applyColorToLabel(this._pillLabel, accent);
                this._applyColorToLabel(this._cardCurLyric, accent);
            } else {
                this._applyColorToLabel(this._pillLabel, '');
                this._applyColorToLabel(this._cardCurLyric, '');
            }
            this._playBtn.set_style(`background-color: ${accent}; color: #0E1117;`);
            this._progressFill.set_style(`background-color: ${accent};`);
        }

        const dotStyle = this._activity.playing
            ? `background-color: ${accent};`
            : (this._activity.kind === 'notification'
                ? 'background-color: #FF9F0A;'
                : 'background-color: rgba(160, 172, 190, 0.45);');
        if (last.dotStyle !== dotStyle) {
            last.dotStyle = dotStyle;
            this._statusDot.set_style(dotStyle);
        }

        this._updateMediaVisuals(this._activity);

        const titleText = this._activity.title || 'Liquid Shell';
        if (last.title !== titleText) {
            last.title = titleText;
            this._cardTitle.clutter_text.set_text(titleText);
        }

        const subText = this._activity.subtitle || '';
        if (last.subtitle !== subText) {
            last.subtitle = subText;
            this._cardSubtitle.visible = Boolean(subText);
            this._cardSubtitle.clutter_text.set_text(subText);
        }

        const bodyText = this._activity.body || '';
        if (last.body !== bodyText) {
            last.body = bodyText;
            this._bodyLabel.visible = Boolean(bodyText);
            if (bodyText)
                this._bodyLabel.clutter_text.set_text(bodyText);
        }

        const sourceText = this._activity.sourceLabel || 'App';
        if (last.source !== sourceText) {
            last.source = sourceText;
            this._cardSource.clutter_text.set_text(sourceText);
        }

        const showPager = this._totalCount > 1;
        this._pagerBox.visible = showPager;
        if (showPager)
            this._pagerLabel.clutter_text.set_text(`${this._currentIndex + 1}/${this._totalCount}`);

        const hasLyrics = Boolean(this._activity.lyric || this._activity.nextLyric);
        this._lyricBox.visible = hasLyrics;
        if (hasLyrics) {
            if (last.curLyric !== this._activity.lyric) {
                last.curLyric = this._activity.lyric;
                this._cardCurLyric.clutter_text.set_text(this._activity.lyric);
            }
            if (last.nextLyric !== this._activity.nextLyric) {
                last.nextLyric = this._activity.nextLyric;
                this._cardNextLyric.visible = Boolean(this._activity.nextLyric);
                if (this._activity.nextLyric)
                    this._cardNextLyric.clutter_text.set_text(this._activity.nextLyric);
            }
        }

        const canControl = Boolean(this._activity.canControl);
        this._controlsBox.visible = canControl;
        this._openBtn.visible = Boolean(
            this._activity.canControl ||
            this._activity.busName ||
            this._activity.desktopEntry ||
            this._activity.kind === 'notification',
        );
        if (last.playing !== this._activity.playing) {
            last.playing = this._activity.playing;
            this._playIcon.icon_name = this._activity.playing
                ? 'media-playback-pause-symbolic'
                : 'media-playback-start-symbolic';
        }

        this._rebuildActions(this._activity);

        if (this._lensEffect) {
            this._lensEffect.updateParams(this._lensParamsForCard());
            this._lensEffect.setDurationMs(this._config?.springDurationMs ?? 190);
        }

        this._container.visible = true;
        if (this._expanded) {
            this._updateProgressUi();
            this._syncKnobVisibility();
            this._syncProgressTimer();
        }
    }

    expand() {
        if (this._expanded || !this._activity)
            return;
        this._expanded = true;

        if (this._activity.kind === 'mpris' && this._activity.busName)
            this._callbacks.onExpandRefresh?.(this._activity.busName);

        const monitor = Main.layoutManager.primaryMonitor ?? Main.layoutManager.currentMonitor;
        this._updateProgressUi();
        this._syncKnobVisibility();
        this._attachExpandEffects();

        const [bx] = this._button.get_transformed_position();
        const [bw] = this._button.get_transformed_size();
        const pillCenterX = bw > 0 ? bx + bw / 2 : monitor.x + monitor.width / 2;
        const cardW = this._islandCard.get_width() > 40 ? this._islandCard.get_width() : 372;
        const localX = Math.round(Math.max(
            12,
            Math.min(monitor.width - cardW - 12, pillCenterX - monitor.x - cardW / 2),
        ));
        this._islandCard.set_position(monitor.x + localX, monitor.y + 4);
        this._islandCard.set_pivot_point(0.5, 0.0);
        this._islandCard.set_scale(0.44, 0.26);
        this._islandCard.opacity = 0;

        this._islandCard.visible = true;
        this._button.ease({
            opacity: 0,
            duration: 140,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
        this._islandCard.ease({
            scale_x: 1.0,
            scale_y: 1.0,
            opacity: 255,
            duration: 220,
            mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
            onComplete: () => {
                if (this._expanded)
                    this._syncTrackLayout();
            },
        });

        this._acquireModal();
        this._connectStageEvents();
        this._syncProgressTimer();
    }

    collapse(immediate = false) {
        this._expanded = false;
        this._draggingProgress = false;
        this._scrubTarget = null;
        if (this._progressTimerId) {
            GLib.source_remove(this._progressTimerId);
            this._progressTimerId = 0;
        }
        if (this._stageEventId && this._eventTarget) {
            this._eventTarget.disconnect(this._stageEventId);
        }
        this._stageEventId = 0;
        this._eventTarget = null;
        this._releaseModal();
        this._detachExpandEffects();

        if (!this._islandCard)
            return;

        if (immediate) {
            this._islandCard.remove_all_transitions();
            this._button?.remove_all_transitions();
            this._islandCard.visible = false;
            if (this._button)
                this._button.opacity = 255;
            return;
        }

        this._button?.ease({
            opacity: 255,
            duration: 150,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
        this._islandCard.ease({
            scale_x: 0.46,
            scale_y: 0.28,
            opacity: 0,
            duration: 150,
            mode: Clutter.AnimationMode.EASE_IN_CUBIC,
            onComplete: () => {
                if (!this._expanded && this._islandCard)
                    this._islandCard.visible = false;
            },
        });
    }

    destroy() {
        this.collapse(true);
        if (this._islandCard) {
            Main.layoutManager.removeChrome(this._islandCard);
            this._islandCard.destroy();
            this._islandCard = null;
        }
        if (this._container) {
            this._container.destroy();
            this._container = null;
        }
        this._ifaceSettings = null;
        this._button = null;
        this._pillRoot = null;
        this._activity = null;
        this._lastRendered = {};
    }
}
