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
import {
    computePillGlowCss,
    formatMs,
    pushToastId,
    selectToastActivities,
} from './islandLogic.js';

const PROGRESS_MS = 1000;
const TOAST_NORMAL_MS = 5000;
const TOAST_PINNED_MS = 8000;
const TOAST_LEAVE_MS = 1800;
const MAX_TOAST_CARDS = 3;
const MAX_SHADER_CARDS = 4;

export class IslandView {
    constructor(callbacks = {}) {
        this._callbacks = callbacks;
        this._config = {};
        this._effectiveMode = 'touch-only';
        this._activity = null;
        this._activities = [];
        this._unreadNotifCount = 0;
        this._position = null;

        // View state: 'closed' | 'toast' | 'expanded'
        this._mode = 'closed';
        this._toastIds = [];
        this._pendingPillUpdate = null;

        this._draggingCard = null; // { id, busName, trackId, cardRec, button, sequence, frac }
        this._lastRendered = {};
        this._cardMap = new Map(); // activity.id -> cardRec

        try {
            this._ifaceSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        } catch (_e) {
            this._ifaceSettings = null;
        }
        try {
            this._notifSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.notifications'});
        } catch (_e) {
            this._notifSettings = null;
        }

        this._progressTimerId = 0;
        this._toastTimerId = 0;
        this._stageEventId = 0;
        this._eventTarget = null;
        this._modalGrab = null;
        this._overviewSigId = 0;
        this._sessionSigId = 0;

        this._buildCompactPill();
        this._buildOverlay();
        this._connectShellLifecycle();
    }

    get mode() {
        return this._mode;
    }

    get isExpanded() {
        return this._mode === 'expanded';
    }

    get visibleCardCount() {
        return this._mode === 'closed' ? 0 : this._cardMap.size;
    }

    _isDarkScheme() {
        try {
            return this._ifaceSettings?.get_string('color-scheme') === 'prefer-dark';
        } catch (_e) {
            return true;
        }
    }

    _allowBanners() {
        try {
            return this._notifSettings ? this._notifSettings.get_boolean('show-banners') : true;
        } catch (_e) {
            return true;
        }
    }

    _connectShellLifecycle() {
        if (Main.overview) {
            this._overviewSigId = Main.overview.connect('showing', () => {
                if (this._mode !== 'closed')
                    this.collapse(true);
            });
        }
        if (Main.sessionMode) {
            this._sessionSigId = Main.sessionMode.connect('updated', () => {
                if (this._mode !== 'closed')
                    this.collapse(true);
            });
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
            track_hover: true,
            button_mask: St.ButtonMask.ONE | St.ButtonMask.TWO | St.ButtonMask.THREE,
            y_align: Clutter.ActorAlign.CENTER,
            child: this._pillRoot,
        });

        this._button.connect('clicked', (_btn, clickedBtn) => {
            if (clickedBtn === Clutter.BUTTON_MIDDLE) {
                this._callbacks.onTogglePlay?.(this._activity?.busName);
                return;
            }
            if (clickedBtn === Clutter.BUTTON_SECONDARY) {
                this._callbacks.onRaiseApp?.(this._activity);
                return;
            }
            this.toggleExpanded();
        });

        // Apply any held pill updates once the user finishes pressing the pill so
        // dynamic text/badge/icon swaps never move pill edges under the pointer mid-click.
        this._button.connect('notify::pressed', () => {
            if (!this._button?.pressed && this._pendingPillUpdate) {
                const payload = this._pendingPillUpdate;
                this._pendingPillUpdate = null;
                this._applyPillUi(payload);
            }
        });

        this._container = new St.Bin({
            visible: false,
            y_align: Clutter.ActorAlign.CENTER,
            child: this._button,
        });
    }

    _buildOverlay() {
        this._overlay = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-overlay',
            reactive: false,
            visible: false,
            track_hover: true,
        });

        const pauseToastIfHovered = () => {
            if (this._mode === 'toast')
                this._cancelToastTimer();
        };
        const resumeToastIfLeft = () => {
            if (this._mode === 'toast' && !this._overlay?.hover)
                this._scheduleToastHide(TOAST_LEAVE_MS);
        };
        this._overlay.connect('enter-event', () => {
            pauseToastIfHovered();
            return Clutter.EVENT_PROPAGATE;
        });
        this._overlay.connect('leave-event', () => {
            resumeToastIfLeft();
            return Clutter.EVENT_PROPAGATE;
        });
        this._overlay.connect('notify::hover', () => {
            if (this._overlay?.hover)
                pauseToastIfHovered();
            else
                resumeToastIfLeft();
        });
        this._overlay.connect('notify::mapped', () => {
            if (!this._overlay?.mapped && this._mode !== 'closed')
                this.collapse(true);
        });

        this._stackBox = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-stack',
            x_expand: true,
        });
        this._scrollView = new St.ScrollView({
            style_class: 'ls-island-scroll',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.NEVER,
            overlay_scrollbars: true,
            x_expand: true,
            child: this._stackBox,
        });

        this._footerRow = new St.BoxLayout({
            style_class: 'ls-island-stack-footer',
            x_align: Clutter.ActorAlign.END,
            visible: false,
        });
        this._clearAllBtn = new St.Button({
            label: '清空全部通知',
            style_class: 'ls-island-clear-all-btn',
            reactive: true,
            can_focus: true,
        });
        this._clearAllBtn.connect('clicked', () => {
            this._toastIds = [];
            this._callbacks.onClearAllNotifications?.();
            this.collapse(false);
        });
        this._footerRow.add_child(this._clearAllBtn);

        this._overlay.add_child(this._scrollView);
        this._overlay.add_child(this._footerRow);

        Main.layoutManager.addTopChrome(this._overlay, {
            affectsStruts: false,
            trackFullscreen: true,
        });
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

    _updatePillVisuals(activity) {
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
            this._smCover.set_style(`background-image: url("${coverUri}");`);
            this._smCoverWrap.set_child(this._smCover);
        } else {
            this._smCover.set_style('');
            if (gicon) {
                this._smFallbackIcon.gicon = gicon;
            } else {
                this._smFallbackIcon.gicon = null;
                this._smFallbackIcon.icon_name = iconName;
            }
            this._smCoverWrap.set_child(this._smFallbackIcon);
        }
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

    _createCardRecord(act) {
        const root = new St.BoxLayout({
            style_class: 'ls-island-card-item',
            reactive: true,
            track_hover: true,
            y_align: Clutter.ActorAlign.CENTER,
        });

        const artWidget = new St.Widget({
            style_class: 'ls-island-card-art',
        });
        const fallbackIcon = new St.Icon({
            icon_name: 'audio-x-generic-symbolic',
            icon_size: 24,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const iconBtn = new St.Button({
            style_class: 'ls-island-card-icon-btn',
            reactive: true,
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
            child: fallbackIcon,
        });

        const centerCol = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-card-center',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });

        const textCol = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            x_expand: true,
        });
        const topRow = new St.BoxLayout({
            style_class: 'ls-island-card-top',
            y_align: Clutter.ActorAlign.CENTER,
        });
        const titleLabel = new St.Label({
            text: '',
            style_class: 'ls-island-card-title',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        titleLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        const tagLabel = new St.Label({
            text: '',
            style_class: 'ls-island-card-tag',
            y_align: Clutter.ActorAlign.CENTER,
        });
        tagLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        topRow.add_child(titleLabel);
        topRow.add_child(tagLabel);

        const midRow = new St.BoxLayout({
            style_class: 'ls-island-card-mid',
            y_align: Clutter.ActorAlign.CENTER,
        });
        const subLabel = new St.Label({
            text: '',
            style_class: 'ls-island-card-sub',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        subLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;

        const timeLabel = new St.Label({
            text: '',
            style_class: 'ls-island-card-time',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        midRow.add_child(subLabel);
        midRow.add_child(timeLabel);

        textCol.add_child(topRow);
        textCol.add_child(midRow);

        const bodyBtn = new St.Button({
            style_class: 'ls-island-card-body-btn',
            reactive: false,
            can_focus: false,
            x_expand: true,
            child: textCol,
        });

        const progressHit = new St.Widget({
            layout_manager: new Clutter.FixedLayout(),
            style_class: 'ls-island-mini-progress-hit',
            reactive: true,
            track_hover: true,
            x_expand: true,
            visible: false,
        });
        const progressTrack = new St.Widget({
            style_class: 'ls-island-mini-progress-bg',
        });
        const progressFill = new St.Widget({
            style_class: 'ls-island-mini-progress-fg',
        });
        progressFill.set_width(0);
        progressTrack.add_child(progressFill);

        const progressKnob = new St.Widget({
            style_class: 'ls-island-mini-progress-knob',
            visible: false,
        });
        progressHit.add_child(progressTrack);
        progressHit.add_child(progressKnob);

        centerCol.add_child(bodyBtn);
        centerCol.add_child(progressHit);

        const rightBox = new St.BoxLayout({
            style_class: 'ls-island-card-right',
            y_align: Clutter.ActorAlign.CENTER,
        });

        const mediaBox = new St.BoxLayout({
            style_class: 'ls-island-card-right',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        const makeMediaBtn = (iconName, cssClass, handler, iconSize = 13) => {
            const icon = new St.Icon({icon_name: iconName, icon_size: iconSize});
            const btn = new St.Button({
                style_class: cssClass,
                child: icon,
                reactive: true,
                can_focus: true,
            });
            btn.connect('clicked', handler);
            return [btn, icon];
        };

        const rec = {
            id: act.id,
            activity: act,
            root,
            iconBtn,
            artWidget,
            fallbackIcon,
            bodyBtn,
            titleLabel,
            tagLabel,
            subLabel,
            timeLabel,
            progressHit,
            progressTrack,
            progressFill,
            progressKnob,
            rightBox,
            mediaBox,
            actionsBox: null,
            prevBtn: null,
            playBtn: null,
            playIcon: null,
            nextBtn: null,
            lensEffect: null,
            last: {},
        };

        const [prevBtn] = makeMediaBtn(
            'media-skip-backward-symbolic',
            'ls-island-mini-ctrl',
            () => this._callbacks.onPrevious?.(rec.activity?.busName),
            13,
        );
        const [playBtn, playIcon] = makeMediaBtn(
            'media-playback-start-symbolic',
            'ls-island-mini-play',
            () => this._callbacks.onTogglePlay?.(rec.activity?.busName),
            15,
        );
        const [nextBtn] = makeMediaBtn(
            'media-skip-forward-symbolic',
            'ls-island-mini-ctrl',
            () => this._callbacks.onNext?.(rec.activity?.busName),
            13,
        );
        rec.prevBtn = prevBtn;
        rec.playBtn = playBtn;
        rec.playIcon = playIcon;
        rec.nextBtn = nextBtn;
        mediaBox.add_child(prevBtn);
        mediaBox.add_child(playBtn);
        mediaBox.add_child(nextBtn);

        const actionsBox = new St.BoxLayout({
            style_class: 'ls-island-card-right',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        rec.actionsBox = actionsBox;

        rightBox.add_child(mediaBox);
        rightBox.add_child(actionsBox);

        root.add_child(iconBtn);
        root.add_child(centerCol);
        root.add_child(rightBox);

        const activateCard = () => {
            const target = rec.activity;
            if (!target)
                return;
            if (target.kind === 'notification')
                this._callbacks.onActivateNotification?.(target.notifId || target.id);
            else
                this._callbacks.onRaiseApp?.(target);
            this._toastIds = this._toastIds.filter(tid => tid !== target.id);
            this.collapse(false);
        };

        iconBtn.connect('clicked', activateCard);
        bodyBtn.connect('clicked', () => {
            if (rec.activity?.kind === 'notification')
                activateCard();
        });

        progressHit.connect('notify::width', () => this._updateCardProgress(rec));
        progressHit.connect('notify::hover', () => this._syncCardKnob(rec));
        progressHit.connect('button-press-event', (_actor, event) => {
            if (event.get_button() !== Clutter.BUTTON_PRIMARY)
                return Clutter.EVENT_PROPAGATE;
            const target = rec.activity;
            if (!target || !(target.durationMs > 0) || target.canSeek === false)
                return Clutter.EVENT_PROPAGATE;
            this._draggingCard = {
                id: target.id,
                busName: target.busName || '',
                trackId: target.trackId || '',
                cardRec: rec,
                button: event.get_button(),
                sequence: event.get_event_sequence?.() ?? null,
                frac: 0,
            };
            this._syncCardKnob(rec);
            const [ex, ey] = event.get_coords();
            this._updateCardScrubFromStagePoint(ex, ey);
            return Clutter.EVENT_STOP;
        });

        return rec;
    }

    _updateCardRecord(rec, act) {
        rec.activity = act;
        const last = rec.last;

        const coverUri = this._resolveCoverUri(act);
        const iconName = act.iconName || 'audio-x-generic-symbolic';
        const gicon = act.gicon || null;
        if (coverUri !== last.coverUri || iconName !== last.iconName || gicon !== last.gicon) {
            last.coverUri = coverUri;
            last.iconName = iconName;
            last.gicon = gicon;
            if (coverUri) {
                rec.artWidget.set_style(`background-image: url("${coverUri}");`);
                rec.iconBtn.set_child(rec.artWidget);
            } else {
                rec.artWidget.set_style('');
                if (gicon) {
                    rec.fallbackIcon.gicon = gicon;
                } else {
                    rec.fallbackIcon.gicon = null;
                    rec.fallbackIcon.icon_name = iconName;
                }
                rec.iconBtn.set_child(rec.fallbackIcon);
            }
        }

        const isNotif = act.kind === 'notification';
        if (last.isNotif !== isNotif) {
            last.isNotif = isNotif;
            rec.bodyBtn.reactive = isNotif;
            rec.bodyBtn.can_focus = isNotif;
        }

        const titleText = act.title || 'Liquid Shell';
        if (last.title !== titleText) {
            last.title = titleText;
            rec.titleLabel.clutter_text.set_text(titleText);
        }

        const tagText = act.sourceLabel || '';
        if (last.tag !== tagText) {
            last.tag = tagText;
            rec.tagLabel.visible = Boolean(tagText);
            if (tagText)
                rec.tagLabel.clutter_text.set_text(tagText);
        }

        const subText = isNotif
            ? (act.body || act.subtitle || '')
            : (act.subtitle || act.body || '');
        if (last.sub !== subText) {
            last.sub = subText;
            rec.subLabel.visible = Boolean(subText);
            if (subText)
                rec.subLabel.clutter_text.set_text(subText);
        }

        const followAccent = this._config?.islandFollowAccent !== false;
        const accent = (followAccent && act.accentHex) ? act.accentHex : '#57D7E8';
        if (last.accent !== accent) {
            last.accent = accent;
            rec.playBtn.set_style(`background-color: ${accent}; color: #0E1117;`);
            rec.progressFill.set_style(`background-color: ${accent};`);
        }

        const canControl = Boolean(act.canControl);
        rec.mediaBox.visible = canControl;
        if (last.playing !== act.playing) {
            last.playing = act.playing;
            rec.playIcon.icon_name = act.playing
                ? 'media-playback-pause-symbolic'
                : 'media-playback-start-symbolic';
        }

        this._rebuildCardActions(rec, act);
        this._updateCardProgress(rec);
        this._syncCardKnob(rec);
    }

    _rebuildCardActions(rec, act) {
        if (act.canControl) {
            rec.actionsBox.visible = false;
            return;
        }
        const actions = act.kind === 'notification'
            ? (act.notifActions || []).slice(0, 1)
            : (act.actions || []).slice(0, 2);
        const canDismiss = act.kind === 'notification' || Boolean(act.canDismiss);
        const sig = JSON.stringify({
            kind: act.kind,
            id: act.id,
            actions: actions.map(a => `${a.id}:${a.label}`),
            canDismiss,
        });
        if (sig === rec.last.actionsSig)
            return;
        rec.last.actionsSig = sig;

        rec.actionsBox.destroy_all_children();
        let count = 0;

        for (const item of actions) {
            const btn = new St.Button({
                label: item.label,
                style_class: 'ls-island-mini-action',
                reactive: true,
                can_focus: true,
            });
            btn.connect('clicked', () => {
                const target = rec.activity;
                if (!target)
                    return;
                if (target.kind === 'notification') {
                    this._callbacks.onInvokeNotifAction?.(target.notifId || target.id, item.id);
                    this._toastIds = this._toastIds.filter(tid => tid !== target.id);
                    this.collapse(false);
                } else {
                    const actionAppId = target.dbusAppId || target.appId;
                    this._callbacks.onInvokeDbusAction?.(actionAppId, item.id);
                }
            });
            rec.actionsBox.add_child(btn);
            count++;
        }

        if (canDismiss) {
            const closeBtn = new St.Button({
                style_class: 'ls-island-mini-close',
                child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 13}),
                reactive: true,
                can_focus: true,
            });
            closeBtn.connect('clicked', () => {
                const target = rec.activity;
                if (!target)
                    return;
                this._toastIds = this._toastIds.filter(tid => tid !== target.id);
                this._callbacks.onDismissActivity?.(target);
            });
            rec.actionsBox.add_child(closeBtn);
            count++;
        }

        rec.actionsBox.visible = count > 0;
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

    _syncCardKnob(rec) {
        if (!rec?.progressKnob)
            return;
        const act = rec.activity;
        const draggingThis = this._draggingCard?.cardRec === rec;
        const canSeek = Boolean(act && act.durationMs > 0 && act.canSeek !== false);
        rec.progressKnob.visible = canSeek && (draggingThis || Boolean(rec.progressHit?.hover));
    }

    _applyCardProgressVisuals(rec, frac, posMs, showTime) {
        const totalW = Math.max(40, Math.round(rec.progressHit?.get_width() || 176));
        rec.progressTrack?.set_size(totalW, 4);
        rec.progressTrack?.set_position(0, 4);
        const fillW = Math.round(totalW * Math.max(0, Math.min(1, frac)));
        rec.progressFill?.set_width(fillW);
        const knobX = Math.max(0, Math.min(totalW - 9, fillW - 4));
        rec.progressKnob?.set_position(knobX, 2);

        rec.timeLabel.visible = Boolean(showTime);
        if (showTime) {
            const dur = rec.activity?.durationMs || 0;
            rec.timeLabel.clutter_text.set_text(`${formatMs(posMs)} / ${formatMs(dur)}`);
        }
    }

    _updateCardProgress(rec) {
        const act = rec?.activity;
        if (!act) {
            if (rec?.progressHit)
                rec.progressHit.visible = false;
            if (rec?.timeLabel)
                rec.timeLabel.visible = false;
            return;
        }
        const dur = act.durationMs || 0;
        if (dur > 0) {
            rec.progressHit.visible = true;
            if (this._draggingCard?.cardRec === rec)
                return;
            const pos = this._currentPositionMs(act);
            const frac = Math.max(0, Math.min(1, pos / dur));
            this._applyCardProgressVisuals(rec, frac, pos, true);
            return;
        }
        if (typeof act.progress === 'number' && Number.isFinite(act.progress)) {
            rec.progressHit.visible = true;
            this._applyCardProgressVisuals(rec, Math.max(0, Math.min(1, act.progress)), 0, false);
            return;
        }
        rec.progressHit.visible = false;
        rec.timeLabel.visible = false;
    }

    _updateAllCardProgress() {
        for (const rec of this._cardMap.values())
            this._updateCardProgress(rec);
    }

    _updateCardScrubFromStagePoint(stageX, stageY) {
        const drag = this._draggingCard;
        if (!drag?.cardRec?.progressHit)
            return;
        const bar = drag.cardRec.progressHit;
        const [ok, lx] = bar.transform_stage_point(stageX, stageY);
        const totalW = Math.max(40, bar.get_width() || 176);
        let relX;
        if (ok) {
            relX = lx;
        } else {
            const [tx] = bar.get_transformed_position();
            relX = stageX - tx;
        }
        const frac = Math.max(0, Math.min(1, relX / totalW));
        drag.frac = frac;
        const dur = drag.cardRec.activity?.durationMs || 0;
        this._applyCardProgressVisuals(drag.cardRec, frac, Math.round(dur * frac), true);
    }

    _finishScrub(commit = true) {
        const drag = this._draggingCard;
        if (!drag)
            return;
        this._draggingCard = null;
        this._syncCardKnob(drag.cardRec);
        if (!commit) {
            this._updateCardProgress(drag.cardRec);
            return;
        }
        const act = drag.cardRec.activity;
        const sameTarget = Boolean(
            act &&
            act.id === drag.id &&
            (act.busName || '') === drag.busName &&
            (act.trackId || '') === drag.trackId &&
            act.canSeek !== false,
        );
        const dur = sameTarget ? (act.durationMs || 0) : 0;
        if (dur > 0) {
            const targetMs = Math.round(dur * drag.frac);
            act.positionMs = targetMs;
            act.updatedAtMs = Date.now();
            this._callbacks.onSeek?.(targetMs, drag.busName);
        }
    }

    _setOverlayInteractive(enabled) {
        if (this._overlay)
            this._overlay.reactive = enabled;
        if (this._clearAllBtn) {
            this._clearAllBtn.reactive = enabled;
            this._clearAllBtn.can_focus = enabled;
        }
        for (const rec of this._cardMap.values()) {
            const isNotif = rec.activity?.kind === 'notification';
            rec.root.reactive = enabled;
            rec.iconBtn.reactive = enabled;
            rec.iconBtn.can_focus = enabled;
            rec.bodyBtn.reactive = enabled && isNotif;
            rec.bodyBtn.can_focus = enabled && isNotif;
            rec.progressHit.reactive = enabled;
            if (rec.prevBtn)
                rec.prevBtn.reactive = enabled;
            if (rec.playBtn)
                rec.playBtn.reactive = enabled;
            if (rec.nextBtn)
                rec.nextBtn.reactive = enabled;
            for (const btn of rec.actionsBox?.get_children?.() ?? [])
                btn.reactive = enabled;
        }
    }

    _detachCardEffects(rec) {
        if (!rec)
            return;
        if (rec.lensEffect) {
            try {
                rec.lensEffect.destroy();
            } catch (_e) {
                // ignore
            }
            rec.lensEffect = null;
        }
        try {
            if (rec.root?.get_effect('ls-island-lens'))
                rec.root.remove_effect_by_name('ls-island-lens');
        } catch (_e) {
            // ignore
        }
        try {
            if (rec.root?.get_effect('ls-island-blur'))
                rec.root.remove_effect_by_name('ls-island-blur');
        } catch (_e) {
            // ignore
        }
    }

    _detachAllCardEffects() {
        for (const rec of this._cardMap.values())
            this._detachCardEffects(rec);
    }

    _lensParamsForCard() {
        const c = this._config || {};
        const shimmer = resolveShimmerColors(c);
        const radius = Math.min(24, Math.max(16, Number(c.cornerRadius) || 20));
        return {
            radius,
            specular: c.specularStrength ?? 0.42,
            fresnel: c.fresnelGloss ?? 0.80,
            angle: c.fresnelAngle ?? 0,
            fringing: c.rgbFringing ?? 0.12,
            tint: parseRgbaColor(c.tintColor, [1, 1, 1, 0.22]),
            edgeGlow: c.edgeGlow ?? 0.50,
            pressBoost: c.pressRefractionBoost ?? 0.35,
            shimmerMode: shimmer.mode,
            shimmerPrimary: shimmer.primary,
            shimmerSecondary: shimmer.secondary,
            shimmerIntensity: shimmer.intensity,
            sweepWidth: c.shimmerBandWidth ?? 0.28,
        };
    }

    _syncCardEffects() {
        const wantShaders =
            this._mode === 'expanded' &&
            this._config?.islandGlassRefraction !== false &&
            this._effectiveMode !== 'eco-css' &&
            this._effectiveMode !== 'paused';

        if (!wantShaders) {
            this._detachAllCardEffects();
            return;
        }

        const params = this._lensParamsForCard();
        const dur = this._config?.springDurationMs ?? 190;
        let idx = 0;
        for (const rec of this._cardMap.values()) {
            if (idx >= MAX_SHADER_CARDS) {
                this._detachCardEffects(rec);
                idx++;
                continue;
            }
            if (!rec.root.get_effect('ls-island-blur')) {
                try {
                    const blur = new Shell.BlurEffect({
                        mode: Shell.BlurMode.BACKGROUND,
                        radius: Math.max(12, Math.min(32, (Number(this._config?.blurRadius) || 8) + 16)),
                        brightness: 0.92,
                    });
                    rec.root.add_effect_with_name('ls-island-blur', blur);
                } catch (_e) {
                    // CSS-only fallback
                }
            }
            if (!rec.lensEffect) {
                try {
                    const lens = new LiquidLensOverlayEffect(params);
                    lens.setDurationMs(dur);
                    rec.root.add_effect_with_name('ls-island-lens', lens);
                    lens.setHoverTarget(true);
                    rec.lensEffect = lens;
                } catch (_e) {
                    rec.lensEffect = null;
                }
            } else {
                rec.lensEffect.updateParams(params);
                rec.lensEffect.setDurationMs(dur);
            }
            idx++;
        }
    }

    _reconcileCards(cards) {
        const wantIds = new Set(cards.map(c => c.id));

        for (const [id, rec] of [...this._cardMap.entries()]) {
            if (!wantIds.has(id)) {
                if (this._draggingCard?.cardRec === rec)
                    this._draggingCard = null;
                this._detachCardEffects(rec);
                this._stackBox.remove_child(rec.root);
                rec.root.destroy();
                this._cardMap.delete(id);
            }
        }

        for (let i = 0; i < cards.length; i++) {
            const act = cards[i];
            let rec = this._cardMap.get(act.id);
            if (!rec) {
                rec = this._createCardRecord(act);
                this._cardMap.set(act.id, rec);
                this._stackBox.insert_child_at_index(rec.root, i);
            } else if (this._stackBox.get_child_at_index(i) !== rec.root) {
                this._stackBox.set_child_at_index(rec.root, i);
            }
            this._updateCardRecord(rec, act);
        }

        const needScroll = cards.length >= 4;
        this._scrollView.vscrollbar_policy = needScroll
            ? St.PolicyType.AUTOMATIC
            : St.PolicyType.NEVER;

        const showFooter = this._mode === 'expanded' && this._unreadNotifCount > 1;
        this._footerRow.visible = showFooter;

        this._syncCardEffects();
    }

    _cardsForCurrentMode() {
        if (this._mode === 'expanded')
            return this._activities;
        if (this._mode === 'toast') {
            const {cards, activeToastIds} = selectToastActivities(this._activities, this._toastIds);
            this._toastIds = activeToastIds;
            return cards;
        }
        return [];
    }

    _syncProgressTimer() {
        if (this._progressTimerId) {
            GLib.source_remove(this._progressTimerId);
            this._progressTimerId = 0;
        }
        if (this._mode === 'closed')
            return;
        const hasPlaying = [...this._cardMap.values()].some(
            rec => rec.activity?.playing && rec.activity?.durationMs > 0,
        );
        if (!hasPlaying)
            return;
        this._progressTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, PROGRESS_MS, () => {
            if (this._mode === 'closed') {
                this._progressTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            const stillPlaying = [...this._cardMap.values()].some(
                rec => rec.activity?.playing && rec.activity?.durationMs > 0,
            );
            if (!stillPlaying) {
                this._progressTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            this._updateAllCardProgress();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _cancelToastTimer() {
        if (this._toastTimerId) {
            GLib.source_remove(this._toastTimerId);
            this._toastTimerId = 0;
        }
    }

    _scheduleToastHide(delayMs) {
        this._cancelToastTimer();
        if (this._mode !== 'toast')
            return;
        this._toastTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, Math.max(400, delayMs), () => {
            this._toastTimerId = 0;
            if (this._mode === 'toast' && !this._overlay?.hover)
                this.collapse(false);
            return GLib.SOURCE_REMOVE;
        });
    }

    _positionOverlay() {
        if (!this._overlay)
            return;
        const monitor = Main.layoutManager.primaryMonitor ?? Main.layoutManager.currentMonitor;
        if (!monitor)
            return;
        const panelH = Math.max(28, Math.round(Main.panel?.height || 32));
        const footerReserve = this._footerRow?.visible ? 42 : 12;
        const maxScrollH = Math.max(180, Math.min(356, monitor.height - panelH - footerReserve - 24));
        this._scrollView?.set_style(`max-height: ${maxScrollH}px;`);

        const [bx] = this._button.get_transformed_position();
        const [bw] = this._button.get_transformed_size();
        const pillCenterX = bw > 0 ? bx + bw / 2 : monitor.x + monitor.width / 2;
        const overlayW = this._overlay.get_width() > 40 ? this._overlay.get_width() : 376;
        const localX = Math.round(Math.max(
            12,
            Math.min(monitor.width - overlayW - 12, pillCenterX - monitor.x - overlayW / 2),
        ));
        this._overlay.set_position(monitor.x + localX, monitor.y + panelH + 6);
    }

    _acquireModal() {
        if (this._modalGrab || !this._overlay)
            return;
        try {
            this._modalGrab = Main.pushModal(this._overlay, {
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

    _disconnectStageEvents() {
        if (this._stageEventId && this._eventTarget) {
            try {
                this._eventTarget.disconnect(this._stageEventId);
            } catch (_e) {
                // ignore
            }
        }
        this._stageEventId = 0;
        this._eventTarget = null;
    }

    _connectStageEvents() {
        if (this._stageEventId)
            return;
        const target = this._modalGrab ? this._overlay : global.stage;
        if (!target)
            return;
        this._eventTarget = target;
        this._stageEventId = target.connect('captured-event', (_actor, event) => {
            if (this._mode !== 'expanded')
                return Clutter.EVENT_PROPAGATE;

            const type = event.type();
            if (type === Clutter.EventType.KEY_PRESS && event.get_key_symbol() === Clutter.KEY_Escape) {
                this.collapse(false);
                return Clutter.EVENT_STOP;
            }

            if (this._draggingCard) {
                const drag = this._draggingCard;
                if (type === Clutter.EventType.TOUCH_CANCEL) {
                    const seq = event.get_event_sequence?.() ?? null;
                    if (!drag.sequence || seq === drag.sequence) {
                        this._finishScrub(false);
                        return Clutter.EVENT_STOP;
                    }
                    return Clutter.EVENT_PROPAGATE;
                }
                if (type === Clutter.EventType.MOTION || type === Clutter.EventType.TOUCH_UPDATE) {
                    const seq = event.get_event_sequence?.() ?? null;
                    if (drag.sequence && seq !== drag.sequence)
                        return Clutter.EVENT_PROPAGATE;
                    if (!drag.sequence && type === Clutter.EventType.TOUCH_UPDATE)
                        return Clutter.EVENT_PROPAGATE;
                    const [ex, ey] = event.get_coords();
                    this._updateCardScrubFromStagePoint(ex, ey);
                    return Clutter.EVENT_STOP;
                }
                if (type === Clutter.EventType.BUTTON_RELEASE) {
                    if (drag.sequence || event.get_button() !== drag.button)
                        return Clutter.EVENT_PROPAGATE;
                    const [ex, ey] = event.get_coords();
                    this._updateCardScrubFromStagePoint(ex, ey);
                    this._finishScrub(true);
                    return Clutter.EVENT_STOP;
                }
                if (type === Clutter.EventType.TOUCH_END) {
                    const seq = event.get_event_sequence?.() ?? null;
                    if (!drag.sequence || seq !== drag.sequence)
                        return Clutter.EVENT_PROPAGATE;
                    const [ex, ey] = event.get_coords();
                    this._updateCardScrubFromStagePoint(ex, ey);
                    this._finishScrub(true);
                    return Clutter.EVENT_STOP;
                }
                return Clutter.EVENT_PROPAGATE;
            }

            if (type === Clutter.EventType.BUTTON_PRESS || type === Clutter.EventType.TOUCH_BEGIN) {
                const targetActor = global.stage.get_event_actor(event);
                if (this._button?.contains(targetActor)) {
                    const btn = type === Clutter.EventType.BUTTON_PRESS ? event.get_button() : Clutter.BUTTON_PRIMARY;
                    if (btn === Clutter.BUTTON_MIDDLE) {
                        this._callbacks.onTogglePlay?.(this._activity?.busName);
                        return Clutter.EVENT_STOP;
                    }
                    if (btn === Clutter.BUTTON_SECONDARY) {
                        this._callbacks.onRaiseApp?.(this._activity);
                        this.collapse(false);
                        return Clutter.EVENT_STOP;
                    }
                    this.collapse(false);
                    return Clutter.EVENT_STOP;
                }
                if (!this._overlay?.contains(targetActor)) {
                    this.collapse(false);
                    return Clutter.EVENT_STOP;
                }
            }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    toggleExpanded() {
        if (this._mode === 'expanded') {
            if (!this._overlay?.visible || this._overlay.opacity === 0) {
                this._mode = 'closed';
                this.expand();
                return;
            }
            this.collapse(false);
            return;
        }
        this.expand();
    }

    showNotificationToast(activity) {
        if (!activity || !this._config?.islandEnabled)
            return;
        if (Main.overview?.visible)
            return;
        if (!this._allowBanners() && !activity.isPinned)
            return;

        // If the user is already browsing the full expanded stack, keep it open and
        // do not queue stale IDs into _toastIds.
        if (this._mode === 'expanded')
            return;

        this._toastIds = pushToastId(this._toastIds, activity.id, MAX_TOAST_CARDS);

        const wasClosed = this._mode === 'closed';
        this._mode = 'toast';
        this._disconnectStageEvents();
        this._releaseModal();

        const cards = this._cardsForCurrentMode();
        if (cards.length === 0) {
            this.collapse(true);
            return;
        }

        this._reconcileCards(cards);
        this._positionOverlay();

        this._overlay.remove_all_transitions();
        this._setOverlayInteractive(true);
        this._overlay.visible = true;

        if (wasClosed) {
            this._overlay.set_pivot_point(0.5, 0.0);
            this._overlay.set_scale(0.94, 0.88);
            this._overlay.translation_y = -12;
            this._overlay.opacity = 0;
            this._overlay.ease({
                scale_x: 1.0,
                scale_y: 1.0,
                translation_y: 0,
                opacity: 255,
                duration: 210,
                mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
            });
        } else {
            this._overlay.set_scale(1.0, 1.0);
            this._overlay.translation_y = 0;
            this._overlay.opacity = 255;
        }

        const hasPinned = cards.some(c => c.isPinned);
        if (!this._overlay.hover)
            this._scheduleToastHide(hasPinned ? TOAST_PINNED_MS : TOAST_NORMAL_MS);
        this._syncProgressTimer();
        this._callbacks.onViewModeChanged?.();
    }

    expand() {
        if (!this._activities.length)
            return;
        if (this._mode === 'expanded' && this._overlay?.visible && this._overlay.opacity > 0)
            return;

        const fromToast = this._mode === 'toast' && this._overlay?.visible;
        this._mode = 'expanded';
        this._toastIds = [];
        this._cancelToastTimer();
        this._callbacks.onExpandRefresh?.();

        this._reconcileCards(this._cardsForCurrentMode());
        this._positionOverlay();

        this._overlay.remove_all_transitions();
        this._setOverlayInteractive(true);
        this._overlay.visible = true;
        this._overlay.set_pivot_point(0.5, 0.0);

        if (fromToast) {
            this._overlay.set_scale(1.0, 1.0);
            this._overlay.translation_y = 0;
            this._overlay.opacity = 255;
        } else {
            this._overlay.set_scale(0.90, 0.78);
            this._overlay.translation_y = -10;
            this._overlay.opacity = 0;
            this._overlay.ease({
                scale_x: 1.0,
                scale_y: 1.0,
                translation_y: 0,
                opacity: 255,
                duration: 210,
                mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
                onComplete: () => {
                    if (this._mode === 'expanded')
                        this._updateAllCardProgress();
                },
            });
        }

        this._acquireModal();
        this._connectStageEvents();
        this._syncProgressTimer();
        this._callbacks.onViewModeChanged?.();
    }

    collapse(immediate = false) {
        const prevMode = this._mode;
        this._mode = 'closed';
        this._toastIds = [];
        this._draggingCard = null;
        this._cancelToastTimer();
        if (this._progressTimerId) {
            GLib.source_remove(this._progressTimerId);
            this._progressTimerId = 0;
        }
        this._disconnectStageEvents();
        this._releaseModal();
        this._detachAllCardEffects();

        if (!this._overlay) {
            if (prevMode !== 'closed')
                this._callbacks.onViewModeChanged?.();
            return;
        }

        this._overlay.remove_all_transitions();
        this._setOverlayInteractive(false);

        if (immediate || prevMode === 'closed') {
            this._overlay.visible = false;
            this._overlay.opacity = 0;
            this._overlay.translation_y = 0;
            this._overlay.set_scale(1.0, 1.0);
            this._reconcileCards([]);
            if (prevMode !== 'closed')
                this._callbacks.onViewModeChanged?.();
            return;
        }

        this._overlay.ease({
            scale_x: 0.94,
            scale_y: 0.86,
            translation_y: -10,
            opacity: 0,
            duration: 150,
            mode: Clutter.AnimationMode.EASE_IN_CUBIC,
            onComplete: () => {
                if (this._mode === 'closed' && this._overlay) {
                    this._overlay.visible = false;
                    this._overlay.translation_y = 0;
                    this._overlay.set_scale(1.0, 1.0);
                    this._reconcileCards([]);
                }
            },
        });
        this._callbacks.onViewModeChanged?.();
    }

    _applyPillUi({config, activity, unreadNotifCount}) {
        if (!activity)
            return;
        const last = this._lastRendered;
        const followAccent = config.islandFollowAccent !== false;
        const accent = (followAccent && activity.accentHex) ? activity.accentHex : '#57D7E8';
        const isDark = this._isDarkScheme();

        const pillText = activity.lyric || activity.title || 'Liquid Shell';
        if (last.pillText !== pillText) {
            last.pillText = pillText;
            this._pillLabel.clutter_text.set_text(pillText);
        }

        const wantGlow = Boolean(activity.playing && config.islandPillGlow !== false);
        const pillGlowCss = wantGlow ? computePillGlowCss(accent, isDark) : '';
        if (last.pillGlowCss !== pillGlowCss) {
            last.pillGlowCss = pillGlowCss;
            this._pillRoot.set_style(pillGlowCss);
        }

        const showUnreadBadge = unreadNotifCount > 0 && activity.kind !== 'notification';
        this._unreadBadge.visible = showUnreadBadge;
        if (showUnreadBadge) {
            const badgeText = unreadNotifCount > 9 ? '9+' : String(unreadNotifCount);
            if (last.unreadText !== badgeText) {
                last.unreadText = badgeText;
                this._unreadBadge.clutter_text.set_text(badgeText);
            }
        }

        if (last.accent !== accent || last.followAccent !== followAccent) {
            last.accent = accent;
            last.followAccent = followAccent;
            if (followAccent && activity.accentHex)
                this._applyColorToLabel(this._pillLabel, accent);
            else
                this._applyColorToLabel(this._pillLabel, '');
        }

        const dotStyle = activity.playing
            ? `background-color: ${accent};`
            : (activity.kind === 'notification'
                ? 'background-color: #FF9F0A;'
                : 'background-color: rgba(160, 172, 190, 0.45);');
        if (last.dotStyle !== dotStyle) {
            last.dotStyle = dotStyle;
            this._statusDot.set_style(dotStyle);
        }

        this._updatePillVisuals(activity);
    }

    render({config, effectiveMode, activity, activities, unreadNotifCount, isClockRelocated}) {
        this._config = config || {};
        this._effectiveMode = effectiveMode || 'touch-only';
        this._activity = activity || null;
        this._activities = Array.isArray(activities)
            ? activities
            : (activity ? [activity] : []);
        this._unreadNotifCount = unreadNotifCount || 0;

        if (this._draggingCard) {
            const match = this._activities.find(a => a.id === this._draggingCard.id);
            const sameTarget = Boolean(
                match &&
                (match.busName || '') === this._draggingCard.busName &&
                (match.trackId || '') === this._draggingCard.trackId &&
                match.canSeek !== false &&
                match.durationMs > 0,
            );
            if (!sameTarget)
                this._finishScrub(false);
        }

        if (!this._config.islandEnabled || !this._activity) {
            this._toastIds = [];
            this._pendingPillUpdate = null;
            if (this._mode !== 'closed')
                this.collapse(true);
            if (this._container)
                this._container.visible = false;
            return;
        }

        this._place(this._config.islandPosition, isClockRelocated);

        const pillPayload = {
            config: this._config,
            activity: this._activity,
            unreadNotifCount: this._unreadNotifCount,
        };
        if (this._button?.pressed) {
            this._pendingPillUpdate = pillPayload;
        } else {
            this._pendingPillUpdate = null;
            this._applyPillUi(pillPayload);
        }

        this._container.visible = true;
        if (this._button && this._button.opacity !== 255)
            this._button.opacity = 255;

        if (this._mode !== 'closed') {
            const cards = this._cardsForCurrentMode();
            if (cards.length === 0) {
                this.collapse(true);
            } else {
                this._reconcileCards(cards);
                this._positionOverlay();
                this._syncProgressTimer();
            }
        }
    }

    destroy() {
        this.collapse(true);
        if (this._overviewSigId && Main.overview) {
            Main.overview.disconnect(this._overviewSigId);
            this._overviewSigId = 0;
        }
        if (this._sessionSigId && Main.sessionMode) {
            Main.sessionMode.disconnect(this._sessionSigId);
            this._sessionSigId = 0;
        }
        if (this._overlay) {
            Main.layoutManager.removeChrome(this._overlay);
            this._overlay.destroy();
            this._overlay = null;
        }
        if (this._container) {
            this._container.destroy();
            this._container = null;
        }
        this._ifaceSettings = null;
        this._notifSettings = null;
        this._button = null;
        this._pillRoot = null;
        this._cardMap.clear();
        this._activity = null;
        this._activities = [];
        this._toastIds = [];
        this._lastRendered = {};
    }
}
