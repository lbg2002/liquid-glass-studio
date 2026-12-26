import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {safeCoverUri} from './bridge/coverUri.js';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { LiquidBackdropGlassEffect } from '../effects/liquidBackdropEffect.js';
import { LiquidLensOverlayEffect } from '../effects/liquidLensEffect.js';
import { parseRgbaColor, resolveShimmerColors } from '../shared/presets.js';
import {
    computePillGlowCss,
    overlayMotion,
    formatMs,
    normalizeIdleStyle,
    idleWeatherColor,
    whaleFrame,
    pushToastId,
    resolveIslandCardStyle,
    selectToastActivities,
    isSingleProgressCard, agentProgressValue, hasDuplicateAgentTrack, islandPopupGeometry, fileCardLayout,
    islandBounds, islandAnchor, syncProgressVisuals,
} from './islandLogic.js';
import {buildProgressCard, buildPillMeter, fitManagedText} from './agentProgressUi.js';
import {directActionId} from './activationLogic.js';
import { IslandToolsPanel } from './islandToolsPanel.js';
import {solarPhase, solarPalette, weatherEdge, weatherIcon} from './weatherModel.js';

const PROGRESS_MS = 1000;
const OSD_HIDE_MS = 1300;
const TOAST_LEAVE_MS = 1000;
const MAX_TOAST_CARDS = 3;
const MAX_SHADER_CARDS = 4;
const CARD_CORNER_RADIUS = 24;
const NATIVE_GLASS_CLASS = 'ls-island-native-glass';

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
        this._overlayTarget=null;
        this._mode = 'closed';
        this._toastIds = [];
        this._hoverOpened = false;
        this._hoverCloseId = 0;
        this._hoverGraceUntil = 0;
        this._revealId = 0;
        this._revealSerial = 0;
        this._idleTickId = 0;
        this._idleAnimationKey = '';
        this._pendingPillUpdate = null;
        this._replyTarget = null;
        this._lastWheelMs = 0;
        this._privacyState = {micActive: false, cameraActive: false, screenShareActive: false};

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
        this._toastDwellDeadlineMs = 0;
        this._toastLeaveDeadlineMs = 0;
        this._toastHardDeadlineMs = 0;
        this._osdTimerId = 0;
        this._osdRepositionIdleId = 0;
        this._osdActive = false;
        this._osdGlassLayer = null;
        this._osdGlassEffect = null;
        this._marqueeTimerId = 0;
        this._marqueeIdleId = 0;
        this._repositionIdleId = 0;
        this._lastViewportW = 0;
        this._destroyed = false;
        this._stageEventId = 0;
        this._eventTarget = null;
        this._modalGrab = null;
        this._overviewSigId = 0;
        this._sessionSigId = 0;

        this._buildCompactPill();
        this._buildOverlay();
        this._buildOsdOverlay();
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
        this._monitorsId=Main.layoutManager.connect('monitors-changed',()=>{
            this._overlayTarget=null;
            if(this._mode!=='closed')this._positionOverlay();
        });
        this._fullscreenId=global.display.connect('in-fullscreen-changed',()=>this._syncIdleAnimation());
        if (Main.overview) {
            this._overviewSigId = Main.overview.connect('showing', () => {
                this._stopIdleAnimation();
                this._cancelHoverClose();
                if (this._mode !== 'closed')
                    this.collapse(true);
            });
            this._overviewHiddenSigId = Main.overview.connect('hidden', () => this._syncIdleAnimation());
        }
        if (Main.sessionMode) {
            this._sessionSigId = Main.sessionMode.connect('updated', () => {
                this._cancelHoverClose();
                if (this._mode !== 'closed')
                    this.collapse(true);
                this._syncIdleAnimation();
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

        this._pillViewport = new St.Widget({
            style_class: 'ls-island-pill-viewport',
            clip_to_allocation: true,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            layout_manager: new Clutter.FixedLayout(),
        });
        this._pillViewport.add_child(this._pillLabel);
        this._idleDecoration = new St.Label({text: '', visible: false, reactive: false,
            y_align: Clutter.ActorAlign.CENTER});
        this._pillViewport.add_child(this._idleDecoration);
        const whaleFile = Gio.File.new_for_uri(import.meta.url).get_parent().get_child('whale.svg');
        this._whale = new St.Icon({gicon: new Gio.FileIcon({file: whaleFile}), icon_size: 36,
            visible: false, reactive: false, width: 36, height: 22});
        this._whale.set_pivot_point(0.5, 0.5);
        this._pillViewport.add_child(this._whale);
        this._pillViewport.connect('notify::allocation', () => {
            const w = Math.round(this._pillViewport?.get_width?.() || 0);
            if (w > 8 && w !== this._lastViewportW) {
                this._lastViewportW = w;
                this._scheduleMarqueeSync();
            }
            this._syncIdleAnimation();
        });

        this._unreadBadgeLabel = new St.Label({
            text: '',
            style_class: 'ls-island-unread-badge-text',
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._unreadBadge = new St.Bin({
            style_class: 'ls-island-unread-badge',
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
            child: this._unreadBadgeLabel,
        });

        this._privacyDot = new St.Widget({
            style_class: 'ls-island-privacy-dot',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });

        this._statusDot = new St.Widget({
            style_class: 'ls-island-status-dot',
            y_align: Clutter.ActorAlign.CENTER,
        });

        const buildSolarEdge = () => {
            const box=new St.BoxLayout({visible:false,y_align:Clutter.ActorAlign.CENTER,style_class:'ls-island-solar-edge'});
            box.solarIcon=new St.Icon({icon_size:13,y_align:Clutter.ActorAlign.CENTER});
            box.solarLabel=new St.Label({y_align:Clutter.ActorAlign.CENTER});
            box.add_child(box.solarIcon);box.add_child(box.solarLabel);
            return box;
        };
        this._solarLeft = buildSolarEdge();
        this._solarRight = buildSolarEdge();
        this._solarRight.set_child_at_index(this._solarRight.solarIcon,1);
        this._solarFiles = Object.fromEntries(['sunrise','sunset'].map(id=>[id,new Gio.FileIcon({
            file:Gio.File.new_for_uri(import.meta.url).get_parent().get_child(id+'-symbolic.svg')
        })]));
        this._pillRoot.add_child(this._solarLeft);
        this._pillRoot.add_child(this._smCoverWrap);
        this._pillRoot.add_child(this._pillViewport);
        this._pillRoot.add_child(this._solarRight);
        this._pillRoot.add_child(this._unreadBadge);
        this._pillRoot.add_child(this._privacyDot);
        this._pillMeter = buildPillMeter();
        this._pillRoot.add_child(this._pillMeter.box);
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
                this._callbacks.onTogglePlay?.(this._activity?.busName,this._activity?.owner);
                return;
            }
            if (clickedBtn === Clutter.BUTTON_SECONDARY) {
                this._callbacks.onRaiseApp?.(this._activity,this._activationOrigin());
                return;
            }
            this.toggleExpanded();
        });

        this._button.connect('scroll-event', (_actor, event) => {
            if ((this._config?.islandPillWheelAction || 'volume') === 'none')
                return Clutter.EVENT_PROPAGATE;
            const now = Date.now();
            if (now - this._lastWheelMs < 85)
                return Clutter.EVENT_STOP;
            const dir = event.get_scroll_direction();
            let delta = 0;
            if (dir === Clutter.ScrollDirection.UP)
                delta = 1;
            else if (dir === Clutter.ScrollDirection.DOWN)
                delta = -1;
            else if (dir === Clutter.ScrollDirection.SMOOTH) {
                const [, dy] = event.get_scroll_delta();
                if (Math.abs(dy) >= 0.25)
                    delta = dy < 0 ? 1 : -1;
            }
            if (delta !== 0) {
                this._lastWheelMs = now;
                this._callbacks.onPillWheel?.(delta);
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });

        // Apply any held pill updates once the user finishes pressing the pill so
        // dynamic text/badge/icon swaps never move pill edges under the pointer mid-click.
        this._button.connect('notify::pressed', () => {
            if (!this._button?.pressed && this._pendingPillUpdate) {
                const payload = this._pendingPillUpdate;
                this._pendingPillUpdate = null;
                this._applyPillUi(payload);
            }
            this._scheduleMarqueeSync();
        });
        this._button.connect('notify::hover', () => {
            this._scheduleMarqueeSync();
            this._syncHoverExpansion();
        });
        this._button.connect('notify::mapped', () => {
            if (!this._button.mapped) {
                this._cancelHoverClose();
                this._stopIdleAnimation();
            } else {
                this._syncIdleAnimation();
            }
        });
        this._button.connect('notify::allocation', () => {
            if (this._mode !== 'closed' && this._overlay?.visible)
                this._positionOverlay();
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

        this._overlay.connect('notify::hover', () => {
            if (this._mode === 'expanded') {
                this._syncHoverExpansion();
                return;
            }
            if (this._mode !== 'toast')
                return;
            if (this._overlay.hover) {
                this._toastLeaveDeadlineMs = 0;
            } else {
                this._toastLeaveDeadlineMs = Date.now() + TOAST_LEAVE_MS;
            }
            this._armToastTimer();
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
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: true,
            x_expand: true,
        });
        this._scrollView.set_child(this._stackBox);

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

        // Inline Quick Reply row (toggled by card reply button)
        this._replyRow = new St.BoxLayout({
            style_class: 'ls-island-reply-row',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        this._replyEntry = new St.Entry({
            style_class: 'ls-island-reply-entry',
            hint_text: '输入回复内容，回车发送…',
            can_focus: true,
            x_expand: true,
        });
        const sendReply = () => {
            const text = this._replyEntry.get_text().trim();
            const target = this._replyTarget;
            if (!text || !target)
                return;
            const accepted=this._callbacks.onSubmitReply?.(target, text);
            if(target.agentGeneration&&accepted!==true)return;
            this._replyEntry.set_text('');
            this._replyTarget = null;
            this._replyRow.visible = false;
        };
        this._replyEntry.clutter_text.connect('activate', sendReply);
        const replySendBtn = new St.Button({
            label: '发送',
            style_class: 'ls-island-reply-send',
            reactive: true,
            can_focus: true,
        });
        replySendBtn.connect('clicked', sendReply);
        this._replySendBtn = replySendBtn;
        this._replyRow.add_child(this._replyEntry);
        this._replyRow.add_child(replySendBtn);

        this._tools = new IslandToolsPanel(this._callbacks.toolHandlers || {}, {
            onCollapseRequest: () => this.collapse(false),
            onLayoutChanged: () => {this._syncWeatherGlass();this._positionOverlay();},
        });

        this._overlay.add_child(this._scrollView);
        this._overlay.add_child(this._footerRow);
        this._overlay.add_child(this._replyRow);
        this._toolWrap=new St.Widget({layout_manager:new Clutter.BinLayout(),x_expand:true,visible:false});
        this._weatherGlassLayer=new St.Widget({style_class:'ls-island-weather-glass-layer',reactive:false,
            x_expand:true,y_expand:true,x_align:Clutter.ActorAlign.FILL,y_align:Clutter.ActorAlign.FILL,visible:false});
        this._toolWrap.add_child(this._weatherGlassLayer);
        this._toolWrap.add_child(this._tools.panelActor);
        this._tools.panelActor.connect('notify::visible',()=>this._syncWeatherGlass());
        this._overlay.add_child(this._toolWrap);
        this._overlay.add_child(this._tools.stripActor);

        Main.layoutManager.addTopChrome(this._overlay, {
            affectsStruts: false,
            trackFullscreen: false,
        });
    }

    _buildOsdOverlay() {
        this._osdOverlay = new St.Widget({
            style_class: 'ls-island-osd-card',
            layout_manager: new Clutter.BinLayout(),
            y_align: Clutter.ActorAlign.CENTER,
            reactive: false,
            visible: false,
            opacity: 0,
        });
        this._osdGlassLayer = new St.Widget({
            style_class: 'ls-island-card-glass',
            reactive: false,
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.FILL,
        });
        const osdContent = new St.BoxLayout({
            style_class: 'ls-island-osd-inner',
            y_align: Clutter.ActorAlign.CENTER,
            x_expand: true,
        });
        this._osdIcon = new St.Icon({
            icon_name: 'audio-volume-high-symbolic',
            icon_size: 16,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const center = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const top = new St.BoxLayout({y_align: Clutter.ActorAlign.CENTER});
        this._osdLabel = new St.Label({
            text: '',
            style_class: 'ls-island-osd-label',
            x_expand: true,
        });
        this._osdLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._osdVal = new St.Label({
            text: '',
            style_class: 'ls-island-osd-val',
        });
        top.add_child(this._osdLabel);
        top.add_child(this._osdVal);

        this._osdTrack = new St.Widget({
            style_class: 'ls-island-osd-bar-bg',
            x_expand: true,
            visible: false,
        });
        this._osdFill = new St.Widget({
            style_class: 'ls-island-osd-bar-fg',
        });
        this._osdTrack.add_child(this._osdFill);

        center.add_child(top);
        center.add_child(this._osdTrack);
        osdContent.add_child(this._osdIcon);
        osdContent.add_child(center);
        this._osdOverlay.add_child(this._osdGlassLayer);
        this._osdOverlay.add_child(osdContent);

        Main.layoutManager.addTopChrome(this._osdOverlay, {
            affectsStruts: false,
            trackFullscreen: false,
        });
    }

    _positionOsd() {
        if (!this._osdOverlay)
            return;
        const monitor = Main.layoutManager.primaryMonitor ?? Main.layoutManager.currentMonitor;
        if (!monitor)
            return;
        const panelH = Math.max(28, Math.round(Main.panel?.height || 32));
        const natW = this._osdOverlay.get_width() > 40 ? this._osdOverlay.get_width() : 320;
        this._osdOverlay.set_position(
            Math.round(monitor.x + (monitor.width - natW) / 2),
            monitor.y + panelH + 6,
        );
    }

    _hideOsdImmediate() {
        if (this._osdTimerId) {
            GLib.source_remove(this._osdTimerId);
            this._osdTimerId = 0;
        }
        if (this._osdRepositionIdleId) {
            GLib.source_remove(this._osdRepositionIdleId);
            this._osdRepositionIdleId = 0;
        }
        this._osdActive = false;
        if (this._osdOverlay) {
            this._osdOverlay.remove_all_transitions();
            this._osdOverlay.opacity = 0;
            this._osdOverlay.visible = false;
        }
        this._syncOsdGlass(false);
    }

    setPrivacyState(state) {
        this._privacyState = state || {micActive: false, cameraActive: false, screenShareActive: false};
        if (this._button?.pressed)
            return;
        this._syncPrivacyDot();
    }

    _syncPrivacyDot() {
        if (!this._privacyDot)
            return;
        const {micActive, cameraActive, screenShareActive} = this._privacyState;
        const want = Boolean(
            this._config?.islandEnablePrivacy !== false &&
            (micActive || cameraActive || screenShareActive),
        );
        this._privacyDot.visible = want;
        if (!want)
            return;
        const color = screenShareActive
            ? '#FF453A'
            : (micActive ? '#FF9F0A' : '#30D158');
        this._privacyDot.set_style(`background-color: ${color}; box-shadow: 0 0 6px ${color};`);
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
        const uri=safeCoverUri(activity?.coverUri);
        if(uri)return uri;
        if (typeof activity?.coverPath==='string'&&activity.coverPath.startsWith('/')&&activity.coverPath.length<=4096) {
            try {
                return safeCoverUri(Gio.File.new_for_path(activity.coverPath).get_uri());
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
        const transfer = act.id?.startsWith('transfer:');
        const adaptive = Boolean(act.agentGeneration);
        const root = new St.Widget({
            style_class: 'ls-island-card-item ' + (transfer ? 'ls-transfer' : adaptive ? 'ls-agent-card-auto' : 'ls-island-standard-size'),
            x_align: Clutter.ActorAlign.CENTER,
            layout_manager: new Clutter.BinLayout(),
            reactive: true,
            track_hover: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const glassLayer = new St.Widget({
            style_class: 'ls-island-card-glass',
            reactive: false,
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.FILL,
        });
        const contentBox = new St.BoxLayout({
            style_class: 'ls-island-card-inner',
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.FILL,
        });
        const lensLayer = new St.Widget({
            style_class: 'ls-island-card-lens',
            reactive: false,
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.FILL,
        });

        const artWidget = new St.Widget({
            style_class: 'ls-island-card-art',
        });
        const fallbackIcon = new St.Icon({
            icon_name: 'audio-x-generic-symbolic',
            icon_size: transfer ? 24 : adaptive ? 16 : 34,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const iconBtn = new St.Button({
            style_class: 'ls-island-card-icon-btn',
            reactive: !adaptive && !transfer,
            can_focus: !adaptive && !transfer,
            y_align: adaptive ? Clutter.ActorAlign.START : Clutter.ActorAlign.CENTER,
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
        const agentClose = adaptive ? new St.Button({
            style_class: 'ls-agent-progress-close',
            child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 13}),
            accessible_name: '关闭卡片', reactive: true, can_focus: true,
            y_align: Clutter.ActorAlign.START, visible: false,
        }) : null;
        if (adaptive) {
            titleLabel.clutter_text.single_line_mode = false;
            titleLabel.clutter_text.line_wrap = true;
            titleLabel.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
            topRow.add_child(agentClose);
        }

        const midRow = new St.BoxLayout({
            style_class: 'ls-island-card-mid',
            orientation: adaptive ? Clutter.Orientation.VERTICAL : Clutter.Orientation.HORIZONTAL,
            y_align: adaptive ? Clutter.ActorAlign.FILL : Clutter.ActorAlign.CENTER,
        });
        const subLabel = new St.Label({
            text: '',
            style_class: 'ls-island-card-sub',
            x_expand: true,
            y_align: adaptive ? Clutter.ActorAlign.FILL : Clutter.ActorAlign.CENTER,
        });
        subLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        subLabel.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;

        const timeLabel = new St.Label({
            text: '',
            style_class: 'ls-island-card-time',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        midRow.add_child(subLabel);
        midRow.add_child(timeLabel);

        if (!adaptive) {
            textCol.add_child(topRow);
            textCol.add_child(midRow);
        }

        // Managed close is a regular focusable child, not inside another button.
        const bodyBtn = adaptive ? topRow : new St.Button({
            style_class: 'ls-island-card-body-btn',
            reactive: false,
            can_focus: false,
            x_expand: true,
            child: textCol,
        });

        const progressHit = new St.Widget({
            layout_manager: new Clutter.FixedLayout(),
            style_class: 'ls-island-mini-progress-hit',
            // FixedLayout must not request the previous track width when actions appear.
            min_width: 0,
            natural_width: 0,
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
        const agentRows = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-agent-rows', visible: false, x_expand: true});
        const agentBody = adaptive ? new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL, style_class: 'ls-agent-card-content', x_expand: true,
        }) : centerCol;
        if (adaptive) agentBody.add_child(midRow);
        let progressRow = null;
        let percentLabel = null;
        if (transfer) {
            progressHit.reactive = false;
            progressHit.y_align = Clutter.ActorAlign.CENTER;
            progressRow = new St.BoxLayout({style_class: 'ls-transfer-meter', visible: false, x_expand: true});
            percentLabel = new St.Label({style_class: 'ls-transfer-percent', y_align: Clutter.ActorAlign.CENTER});
            progressRow.add_child(progressHit);
            progressRow.add_child(percentLabel);
            agentBody.add_child(progressRow);
        } else {
            agentBody.add_child(progressHit);
        }
        agentBody.add_child(agentRows);
        const agentScroll = adaptive ? new St.ScrollView({
            hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: true, x_expand: true, visible: false,
        }) : null;
        if (agentScroll) {
            agentScroll.set_child(agentBody);
            centerCol.add_child(agentScroll);
        }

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
            glassLayer,
            contentBox,
            centerCol,
            adaptive,
            agentClose,
            agentScroll,
            midRow,
            agentRows,
            lensLayer,
            iconBtn,
            artWidget,
            fallbackIcon,
            bodyBtn,
            titleLabel,
            tagLabel,
            subLabel,
            timeLabel,
            progressHit, progressRow, percentLabel,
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
            glassEffect: null,
            lensEffect: null,
            last: {},
        };

        const [prevBtn] = makeMediaBtn(
            'media-skip-backward-symbolic',
            'ls-island-mini-ctrl',
            () => this._callbacks.onPrevious?.(rec.activity?.busName,rec.activity?.owner),
            15,
        );
        const [playBtn, playIcon] = makeMediaBtn(
            'media-playback-start-symbolic',
            'ls-island-mini-play',
            () => this._callbacks.onTogglePlay?.(rec.activity?.busName,rec.activity?.owner),
            17,
        );
        const [nextBtn] = makeMediaBtn(
            'media-skip-forward-symbolic',
            'ls-island-mini-ctrl',
            () => this._callbacks.onNext?.(rec.activity?.busName,rec.activity?.owner),
            15,
        );
        rec.prevBtn = prevBtn;
        rec.playBtn = playBtn;
        rec.playIcon = playIcon;
        rec.nextBtn = nextBtn;
        mediaBox.add_child(prevBtn);
        mediaBox.add_child(playBtn);
        mediaBox.add_child(nextBtn);

        const actionsBox = new St.BoxLayout({
            style_class: 'ls-island-card-right ls-island-inline-actions',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        rec.actionsBox = actionsBox;
        rec.normalActionsBox = actionsBox;
        rec.richActionsBox = new St.BoxLayout({orientation:Clutter.Orientation.VERTICAL,style_class:'ls-island-card-right',x_expand:true,visible:false});
        centerCol.add_child(rec.richActionsBox);

        rightBox.add_child(mediaBox);
        rightBox.add_child(actionsBox);

        contentBox.add_child(iconBtn);
        contentBox.add_child(centerCol);
        contentBox.add_child(rightBox);
        root.add_child(glassLayer);
        root.add_child(contentBox);
        root.add_child(lensLayer);

        root.connect('notify::hover', () => {
            if (!rec.lensEffect)
                return;
            const hovered = Boolean(root.hover);
            rec.lensEffect.setHoverTarget(hovered);
            if (hovered && this._config?.shimmerSweepOnTouch && this._config?.shimmerStyle !== 'none')
                rec.lensEffect.triggerSweep(this._config?.shimmerSweepDurationMs ?? 380);
        });
        root.connect('motion-event', (_actor, event) => {
            if (!rec.lensEffect || !this._config?.hoverSpecularFollow)
                return Clutter.EVENT_PROPAGATE;
            const [sx, sy] = event.get_coords();
            const [ok, lx, ly] = root.transform_stage_point(sx, sy);
            if (ok && root.width > 0 && root.height > 0)
                rec.lensEffect.setPointerNormalized(lx / root.width, ly / root.height);
            return Clutter.EVENT_PROPAGATE;
        });

        if (agentClose) {
            this._watchManagedFocus(agentClose);
            agentClose.connect('clicked', () => this._dismissRenderedCard(rec));
        }
        const activateCard = () => {
            const target = rec.activity;
            if (!target)
                return;
            if (target.kind === 'notification')
                this._callbacks.onActivateNotification?.(target.notifId || target.id,this._activationOrigin());
            else if (directActionId(target))
                this._callbacks.onInvokeDbusAction?.(target,directActionId(target),this._activationOrigin());
            else
                this._callbacks.onRaiseApp?.(target,this._activationOrigin());
            this._toastIds = this._toastIds.filter(tid => tid !== target.id);
            this.collapse(false);
        };

        iconBtn.connect('clicked', activateCard);
        if (!adaptive) bodyBtn.connect('clicked', () => {
            if (rec.activity?.kind === 'notification' || directActionId(rec.activity))
                activateCard();
        });
        root.connect('button-press-event', (_actor, event) => {
            const target = rec.activity;
            if (target && target.kind !== 'notification' &&
                event.get_button() === Clutter.BUTTON_SECONDARY) {
                this._callbacks.onPinActivity?.(target);
                return Clutter.EVENT_STOP;
            }
            if (!target || target.kind !== 'notification')
                return Clutter.EVENT_PROPAGATE;
            if (event.get_button() === Clutter.BUTTON_SECONDARY) {
                const shift = (event.get_state() & Clutter.ModifierType.SHIFT_MASK) !== 0;
                if (shift)
                    this._callbacks.onQuickMuteApp?.(target);
                else
                    this._callbacks.onQuickPinApp?.(target);
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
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
                owner: target.owner || '',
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

    _dismissRenderedCard(rec) {
        const target = rec.activity;
        if (!target) return;
        this._toastIds = this._toastIds.filter(id => id !== target.id);
        this._callbacks.onDismissActivity?.(target);
    }

    _updateCardRecord(rec, act) {
        rec.activity = act;
        const last = rec.last;

        if (isSingleProgressCard(act)) {
            if (!rec.compactProgress) {
                rec.compactProgress = buildProgressCard(() => {
                    const target = rec.activity;
                    if (!target?.canDismiss) return;
                    this._dismissRenderedCard(rec);
                });
                rec.root.insert_child_below(rec.compactProgress.box, rec.lensLayer);
            }
            if (rec.contentBox.visible) {
                rec.root.remove_style_class_name('ls-agent-card-auto');
                rec.root.add_style_class_name('ls-agent-progress-surface');
                rec.contentBox.hide();
            }
            rec.compactProgress.box.show();
            rec.compactProgress.update(act, agentProgressValue(act),
                this._config?.islandFollowAccent !== false ? act.accentHex : '');
            return;
        }
        if (rec.compactProgress?.box.visible) {
            rec.compactProgress.box.hide();
            rec.contentBox.show();
            rec.root.remove_style_class_name('ls-agent-progress-surface');
            rec.root.add_style_class_name('ls-agent-card-auto');
            delete last.agentRows;
        }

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

        if (rec.progressRow) {
            rec.progressRow.visible = Boolean(act.transferPercent);
            if (last.percent !== act.transferPercent) {
                rec.percentLabel.clutter_text.set_text(act.transferPercent || '');
                last.percent = act.transferPercent;
            }
            if (last.tone !== act.transferTone) {
                if (last.tone) rec.iconBtn.remove_style_class_name('ls-transfer-' + last.tone);
                rec.iconBtn.add_style_class_name('ls-transfer-' + act.transferTone);
                last.tone = act.transferTone;
            }
        }
        const tagText = rec.progressRow ? act.transferTag : act.groupCount > 1
            ? `${act.sourceLabel || '通知'} (${act.groupCount})`
            : (act.sourceLabel || '');
        if (last.tag !== tagText) {
            last.tag = tagText;
            rec.tagLabel.visible = Boolean(tagText);
            if (tagText)
                rec.tagLabel.clutter_text.set_text(tagText);
        }

        const subText = (isNotif||act.agentInteraction)
            ? (act.body || act.subtitle || '')
            : (act.subtitle || act.body || '');
        const rich=Boolean(act.agentGeneration&&(act.agentInteraction||act.agentComponents?.length));
        const multiLine = rec.adaptive || (isNotif && (Number(this._config?.islandCardHeight) || 104) >= 84);
        if (last.multiLine !== multiLine) {
            last.multiLine = multiLine;
            rec.subLabel.clutter_text.single_line_mode = !multiLine;
            rec.subLabel.clutter_text.line_wrap = multiLine;
            rec.subLabel.clutter_text.ellipsize = rec.adaptive ? Pango.EllipsizeMode.NONE :
                rec.progressRow ? Pango.EllipsizeMode.MIDDLE : Pango.EllipsizeMode.END;
        }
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
        rec.prevBtn.visible=act.canPrevious!==false;
        rec.playBtn.visible=act.canPlayPause!==false;
        rec.nextBtn.visible=act.canNext!==false;
        if (last.playing !== act.playing) {
            last.playing = act.playing;
            rec.playIcon.icon_name = act.playing
                ? 'media-playback-pause-symbolic'
                : 'media-playback-start-symbolic';
        }

        this._syncAgentRows(rec,act,rich);
        this._rebuildCardActions(rec, act);
        this._updateCardProgress(rec);
        this._syncCardKnob(rec);
        if (rec.adaptive) {
            rec.agentClose.visible = Boolean(act.canDismiss);
            rec.midRow.visible = Boolean(subText || rec.timeLabel.visible);
            rec.agentScroll.visible = rec.midRow.visible || rec.progressHit.visible || rec.agentRows.visible;
        }
    }

    _syncAgentRows(rec,act,rich){
        const components=rich?(act.agentComponents||[]):[];
        const accent = this._config?.islandFollowAccent !== false ? act.accentHex : '';
        const sig = JSON.stringify([rich, components, accent]);
        if(sig===rec.last.agentRows)return;
        rec.last.agentRows=sig;
        rec.agentRows.destroy_all_children();
        rec.agentRows.visible=rich&&components.some(x=>x.type!=='button');
        // Rich cards retain the original glass/lens actors and use bounded
        // vertical native widgets. Ordinary notification geometry is untouched.
        if(rich){
            // Do not detach/reparent a live St actor: on newer Shell versions
            // the old parent may release the actor before it is reused.
            if(rec.actionsBox!==rec.richActionsBox){
                rec.normalActionsBox.destroy_all_children();
                rec.normalActionsBox.visible=false;
                rec.actionsBox=rec.richActionsBox;
                rec.last.actionsSig=null;
            }
            rec.rightBox.visible=false;
            rec.actionsBox.x_align=Clutter.ActorAlign.FILL;
            rec.actionsBox.y_align=Clutter.ActorAlign.START;
            const label = (text, cls = 'ls-island-card-sub', wrap = true) => {
                const actor = new St.Label({text, style_class: cls, x_expand: wrap});
                actor.clutter_text.ellipsize = wrap ? Pango.EllipsizeMode.NONE : Pango.EllipsizeMode.END;
                actor.clutter_text.line_wrap = wrap;
                actor.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
                return actor;
            };
            for(const item of components){
                if(item.type==='button')continue;
                if(item.type==='metric'){
                    const row=new St.BoxLayout({style_class:'ls-island-agent-metric',x_expand:true});
                    row.add_child(label(item.label));
                    row.add_child(label(item.value,'ls-island-agent-value'));
                    rec.agentRows.add_child(row);
                }else if(item.type==='list'){
                    for(const text of item.items){rec.agentRows.add_child(label('• '+text));}
                }else if(item.type==='checklist'){
                    for(const entry of item.items){rec.agentRows.add_child(label((entry.done?'✓ ':'○ ')+entry.label));}
                }else if(item.type==='progress'){
                    const row=new St.BoxLayout({style_class:'ls-island-agent-metric'});
                    row.add_child(label(item.label||'进度'));
                    row.add_child(label((item.value === 1 ? 100 : Math.min(99, Math.round(item.value * 100))) + '%',
                        'ls-island-agent-value ls-agent-stable-percent', false));
                    rec.agentRows.add_child(row);
                    const bar=new St.Widget({style_class:'ls-island-agent-progress',layout_manager:new Clutter.FixedLayout(),x_expand:true,height:5});
                    const fill=new St.Widget({style_class:'ls-island-agent-fill',height:5});
                    if (/^#[0-9a-fA-F]{6}$/.test(accent || '')) fill.set_style('background-color: ' + accent + ';');
                    bar.add_child(fill);
                    const sync=()=>fill.set_width(Math.round(Math.max(0,bar.width)*item.value));
                    bar.connect('notify::width',sync);sync();
                    rec.agentRows.add_child(bar);
                }else{
                    rec.agentRows.add_child(label(item.value));
                }
            }
        }else{
            if(rec.actionsBox!==rec.normalActionsBox){
                rec.richActionsBox.destroy_all_children();
                rec.richActionsBox.visible=false;
                rec.actionsBox=rec.normalActionsBox;
                rec.last.actionsSig=null;
            }
            rec.rightBox.visible = !rec.adaptive;
        }
    }

    _watchManagedFocus(actor) {
        actor.connect('key-focus-in', () => {
            const scroll = this._scrollView;
            const adjustment = scroll?.vadjustment;
            if (!actor.mapped || !scroll?.mapped || !adjustment || adjustment.page_size >= adjustment.upper)
                return;
            const [, y] = actor.get_transformed_position();
            const [, height] = actor.get_transformed_size();
            const [, top] = scroll.get_transformed_position();
            const [, page] = scroll.get_transformed_size();
            const delta = y < top ? y - top : Math.max(0, y + height - top - page);
            if (delta) adjustment.set_value(Math.min(adjustment.upper - adjustment.page_size,
                Math.max(adjustment.lower, adjustment.value + delta)));
        });
    }

    _wrapManagedButton(button) {
        this._watchManagedFocus(button);
        button.remove_style_class_name('ls-island-mini-action');
        button.add_style_class_name('ls-agent-option');
        const text = button.get_child()?.clutter_text;
        if (!text) return;
        text.single_line_mode = false;
        text.line_wrap = true;
        text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        text.ellipsize = Pango.EllipsizeMode.NONE;
    }

    _rebuildCardActions(rec, act) {
        if (act.canControl) {
            rec.actionsBox.visible = false;
            return;
        }
        const actions = act.kind === 'notification'
            ? (act.notifActions || []).slice(0, 1)
            : (act.actions || []).slice(0, 3);
        const otpCode = act.otpCode && this._config?.islandNotifOtpCopy !== false ? String(act.otpCode) : '';
        const showSnooze = act.kind === 'notification' && this._config?.islandNotifSnooze !== false;
        const showReply = Boolean(act.supportsReply && (act.agentInteraction==='input'||this._config?.islandNotifQuickReply !== false));
        const canDismiss = act.kind === 'notification' || Boolean(act.canDismiss);
        const sig = JSON.stringify({
            kind: act.kind,
            id: act.id,
            otpCode,
            showSnooze,
            showReply,
            generation: act.agentGeneration,
            actions: actions.map(a => `${a.id}:${a.label}`),
            canDismiss,
        });
        if (sig === rec.last.actionsSig)
            return;
        rec.last.actionsSig = sig;

        rec.actionsBox.destroy_all_children();
        let count = 0;

        if (otpCode) {
            const otpBtn = new St.Button({
                label: `复制 ${otpCode}`,
                style_class: 'ls-island-otp-btn',
                reactive: true,
                can_focus: true,
            });
            otpBtn.connect('clicked', () => {
                this._callbacks.onCopyOtp?.(otpCode);
                if (this._mode === 'toast') {
                    this._toastIds = this._toastIds.filter(tid => tid !== act.id);
                    this.collapse(false);
                }
            });
            rec.actionsBox.add_child(otpBtn);
            count++;
        }

        if (showReply) {
            const replyBtn = new St.Button({
                style_class: act.agentInteraction==='input'?'ls-island-mini-action':'ls-island-mini-snooze',
                ...(act.agentInteraction==='input'?{label:'输入回复'}:{child:new St.Icon({icon_name: 'mail-reply-sender-symbolic', icon_size: 12})}),
                reactive: true,
                can_focus: true,
            });
            if (rec.adaptive) this._wrapManagedButton(replyBtn);
            replyBtn.connect('clicked', () => {
                const target = rec.activity;
                if (!target)
                    return;
                if (this._replyTarget?.id === target.id && this._replyRow.visible) {
                    this._replyTarget = null;
                    this._replyEntry.set_text('');
                    this._replyRow.visible = false;
                } else {
                    if (this._replyTarget?.id !== target.id)
                        this._replyEntry.set_text('');
                    this._replyTarget = target;
                    this._replyEntry.clutter_text.set_max_length(target.agentGeneration?500:0);
                    this._replyEntry.set_hint_text(target.replyPlaceholder || '输入回复内容，回车发送…');
                    this._replyRow.visible = true;
                    this._replyEntry.grab_key_focus?.();
                }
                this._positionOverlay();
            });
            rec.actionsBox.add_child(replyBtn);
            count++;
        }

        if (showSnooze) {
            const snoozeBtn = new St.Button({
                style_class: 'ls-island-mini-snooze',
                child: new St.Icon({icon_name: 'alarm-symbolic', icon_size: 12}),
                reactive: true,
                can_focus: true,
            });
            snoozeBtn.accessible_name = act.groupedIds?.length > 1 ? '仅稍后提醒最新一条' : '15 分钟后提醒';
            snoozeBtn.connect('clicked', () => {
                const target = rec.activity;
                if (!target)
                    return;
                this._toastIds = this._toastIds.filter(tid => tid !== target.id);
                this._callbacks.onSnoozeNotification?.(target.notifId || target.id, 15);
            });
            rec.actionsBox.add_child(snoozeBtn);
            count++;
        }

        const multi = act.agentInteraction === 'multi';
        const form = act.agentInteraction === 'form';
        if (multi || form) {
            const selected = new Set();
            const fields = new Map();
            const submit = new St.Button({label:'提交', style_class:'ls-island-mini-action',
                reactive:true, can_focus:true, x_expand:true});
            if (rec.adaptive) this._wrapManagedButton(submit);
            for (const item of actions) {
                if (form) {
                    const entry = new St.Entry({hint_text:item.label, accessible_name:item.label,
                        style_class:'ls-island-reply-entry',can_focus:true,x_expand:true});
                    entry.clutter_text.set_max_length(120);
                    if (rec.adaptive) this._watchManagedFocus(entry);
                    fields.set(item.id,entry);
                    rec.actionsBox.add_child(entry);
                } else {
                    const toggle = new St.Button({label:'○  '+item.label,reactive:true,
                        can_focus:true,x_expand:true,style_class:'ls-island-mini-action ls-island-choice'});
                    if (rec.adaptive) this._wrapManagedButton(toggle);
                    toggle.connect('clicked',()=>{
                        if (!selected.delete(item.id)) selected.add(item.id);
                        toggle.label=(selected.has(item.id)?'✓  ':'○  ')+item.label;
                        submit.label='提交 · '+selected.size+' 项';
                    });
                    rec.actionsBox.add_child(toggle);
                }
            }
            submit.connect('clicked',()=>{
                const value = form ? Object.fromEntries([...fields].map(([id,entry])=>[id,entry.get_text().trim()])) : [...selected];
                if (form && Object.values(value).some(x=>!x || x.length>120)) {
                    submit.label='请填写全部字段，每项不超过 120 字符';
                    return;
                }
                if (multi && !value.length) {
                    submit.label='请至少选择一项';
                    return;
                }
                this._callbacks.onInvokeDbusAction?.(rec.activity,value);
            });
            rec.actionsBox.add_child(submit);
            count += actions.length+1;
        }
        for (const item of (multi || form) ? [] : actions) {
            const btn = new St.Button({
                label: item.label,
                style_class: rec.progressRow && item.id === 'accept'
                    ? 'ls-island-mini-action ls-transfer-accept'
                    : act.agentInteraction === 'choice'
                    ? 'ls-island-mini-action ls-island-choice' : 'ls-island-mini-action',
                x_expand: act.agentInteraction === 'choice',
                reactive: true,
                can_focus: true,
            });
            if (rec.adaptive) {
                btn.x_expand = true;
                this._wrapManagedButton(btn);
            } else if (/^[\p{Script=Han}]{1,4}$/u.test(item.label)) {
                // Let the title yield first. Keep arbitrary long app labels shrinkable.
                const child = btn.get_child();
                const text = child?.clutter_text ?? child;
                if (text instanceof Clutter.Text)
                    text.ellipsize = Pango.EllipsizeMode.NONE;
            }
            btn.connect('clicked', () => {
                const target = rec.activity;
                if (!target)
                    return;
                if (target.kind === 'notification') {
                    if((target.notifId||target.id)!==(act.notifId||act.id))return;
                    const handled=this._callbacks.onInvokeNotifAction?.(target.notifId || target.id, item.id,this._activationOrigin());
                    if(handled){this._toastIds = this._toastIds.filter(tid => tid !== target.id);this.collapse(false);}
                } else {
                    const direct = directActionId(target)===item.id;
                    const handled = this._callbacks.onInvokeDbusAction?.(target, item.id,
                        direct ? this._activationOrigin() : null);
                    if (direct && handled) {
                        this._toastIds = this._toastIds.filter(tid => tid !== target.id);
                        this.collapse(false);
                    }
                }
            });
            rec.actionsBox.add_child(btn);
            count++;
        }

        if (canDismiss && !rec.adaptive) {
            const closeBtn = new St.Button({
                style_class: 'ls-island-mini-close',
                child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 13}),
                reactive: true,
                can_focus: true,
            });
            closeBtn.accessible_name = act.groupedIds?.length > 1 ? '关闭整组' : '关闭';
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
        const nativeAnchor=activity.positionAnchorMs;
        if(activity.playing&&Number.isFinite(nativeAnchor)&&nativeAnchor>=0)
            pos+=Math.max(0,GLib.get_monotonic_time()/1000-nativeAnchor)*(Number.isFinite(activity.rate)?activity.rate:1);
        else if (activity.playing && activity.updatedAtMs > 0)
            pos += Math.max(0, Date.now() - activity.updatedAtMs)*(Number.isFinite(activity.rate)?activity.rate:1);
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

    _applyCardProgressVisuals(rec, frac, posMs, showTime, countdown = false) {
        const width = Math.max(40, Math.round(rec.progressHit?.get_width() || 176));
        const label = countdown ? `剩余 ${formatMs(posMs)}` : showTime
            ? `${formatMs(posMs)} / ${formatMs(rec.activity?.durationMs || 0)}` : '';
        syncProgressVisuals(rec, width, frac, label);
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
        const countdownEnd = act.countdownEndMs || 0;
        if (countdownEnd > Date.now()) {
            const rem = Math.max(0, countdownEnd - Date.now());
            const total = act.durationMs > 0 ? act.durationMs : Math.max(1000, rem);
            const frac = Math.max(0, Math.min(1, 1 - rem / total));
            rec.progressHit.visible = true;
            this._applyCardProgressVisuals(rec, frac, rem, true, true);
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
        if (typeof act.progress === 'number' && Number.isFinite(act.progress) && !hasDuplicateAgentTrack(act)) {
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
            (act.owner || '') === drag.owner &&
            (act.trackId || '') === drag.trackId &&
            act.canSeek !== false,
        );
        const dur = sameTarget ? (act.durationMs || 0) : 0;
        if (dur > 0) {
            const targetMs = Math.round(dur * drag.frac);
            this._callbacks.onSeek?.(targetMs,drag.busName,drag.owner,drag.trackId);
        }
    }

    _setOverlayInteractive(enabled) {
        if (this._overlay)
            this._overlay.reactive = enabled;
        if (this._scrollView)
            this._scrollView.reactive = enabled;
        if (this._clearAllBtn) {
            this._clearAllBtn.reactive = enabled;
            this._clearAllBtn.can_focus = enabled;
        }
        if (this._replyEntry)
            this._replyEntry.reactive = enabled;
        if (this._replySendBtn)
            this._replySendBtn.reactive = enabled;
        this._tools?.setInteractive(enabled);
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

    _backdropParamsForCard(radius = CARD_CORNER_RADIUS) {
        const c = this._config || {};
        const dark = this._isDarkScheme();
        const rawTintStr = (c.adaptiveThemeTint && dark)
            ? c.darkModeTintColor
            : c.tintColor;
        const parsedTint = parseRgbaColor(
            rawTintStr,
            dark ? [0.10, 0.13, 0.19, 0.56] : [0.95, 0.97, 1.0, 0.56],
        );
        const tintAlpha = dark
            ? Math.max(0.46, Math.min(0.76, (c.tintStrength ?? 0.28) + 0.34))
            : Math.max(0.42, Math.min(0.72, (c.tintStrength ?? 0.28) + 0.26));
        const tintRgb = dark
            ? [
                Math.min(0.24, parsedTint[0] * 0.45),
                Math.min(0.28, parsedTint[1] * 0.45),
                Math.min(0.36, parsedTint[2] * 0.45),
            ]
            : [parsedTint[0], parsedTint[1], parsedTint[2]];

        return {
            radius,
            blurRadius: Math.max(12, Math.min(36, (Number(c.blurRadius) || 7) * 2.4 + 4)),
            strength: Math.max(0.2, Math.min(1.0, Number(c.refractionStrength) ?? 0.92)),
            bezel: Math.max(12, Math.min(48, Number(c.bezelWidth) || 30)),
            thickness: Math.max(0.5, Math.min(4.0, Number(c.glassThickness) || 1.5)),
            rimSpread: Math.max(1.2, Math.min(6.0, Number(c.rimSpread) || 4.4)),
            snellCurve: Math.max(0.0, Math.min(1.0, Number(c.snellCurve) ?? 0.60)),
            reach: Math.max(4, Math.min(32, Number(c.refractionReach) || 16)),
            fringing: Math.max(0.0, Math.min(0.4, Number(c.rgbFringing) ?? 0.08)),
            fresnel: Math.max(0.0, Math.min(1.0, Number(c.fresnelGloss) ?? 0.85)),
            angle: Number(c.fresnelAngle) || -15,
            fresnelWidth: Math.max(0.5, Math.min(4.5, Number(c.fresnelWidth) || 2.1)),
            specular: Math.max(0.0, Math.min(1.0, Number(c.specularStrength) ?? 0.45)),
            edgeBorder: Math.max(0.0, Math.min(1.0, Number(c.edgeBorder) ?? 0.45)),
            edgeGlow: Math.max(0.0, Math.min(1.0, Number(c.edgeGlow) ?? 0.45)),
            tint: [tintRgb[0], tintRgb[1], tintRgb[2], tintAlpha],
            frostNoise: Math.max(0.0, Math.min(0.4, Number(c.frostNoise) || 0.0)),
        };
    }

    _syncOsdGlass(active) {
        if (!this._osdOverlay || !this._osdGlassLayer)
            return;
        const style = resolveIslandCardStyle(this._config, this._effectiveMode);
        const wantNative = Boolean(active && style === 'liquid-glass');

        if (!wantNative) {
            this._osdOverlay.remove_style_class_name?.(NATIVE_GLASS_CLASS);
            if (this._osdGlassEffect) {
                try {
                    if (this._osdGlassLayer.get_effect('ls-island-osd-glass'))
                        this._osdGlassLayer.remove_effect_by_name('ls-island-osd-glass');
                    this._osdGlassEffect.destroy();
                } catch (_e) {
                    // ignore
                }
                this._osdGlassEffect = null;
            }
            return;
        }

        const params = this._backdropParamsForCard(999);
        if (!this._osdGlassEffect) {
            try {
                const eff = new LiquidBackdropGlassEffect(params, () => {
                    this._osdOverlay?.remove_style_class_name?.(NATIVE_GLASS_CLASS);
                });
                this._osdGlassLayer.add_effect_with_name('ls-island-osd-glass', eff);
                this._osdGlassEffect = eff;
            } catch (_e) {
                this._osdGlassEffect = null;
            }
        } else {
            this._osdGlassEffect.updateParams(params);
        }

        if (this._osdGlassEffect && !this._osdGlassEffect.isUnsupported)
            this._osdOverlay.add_style_class_name?.(NATIVE_GLASS_CLASS);
        else
            this._osdOverlay.remove_style_class_name?.(NATIVE_GLASS_CLASS);
    }

    _detachCardEffects(rec, removeNativeClass = true) {
        if (!rec)
            return;
        if (removeNativeClass)
            rec.root?.remove_style_class_name?.(NATIVE_GLASS_CLASS);
        if (rec.glassEffect) {
            try {
                if (rec.glassLayer?.get_effect('ls-island-backdrop-glass'))
                    rec.glassLayer.remove_effect_by_name('ls-island-backdrop-glass');
                rec.glassEffect.destroy();
            } catch (_e) {
                // ignore
            }
            rec.glassEffect = null;
        }
        if (rec.lensEffect) {
            try {
                rec.lensEffect.destroy();
            } catch (_e) {
                // ignore
            }
            rec.lensEffect = null;
        }
        try {
            if (rec.lensLayer?.get_effect('ls-island-lens'))
                rec.lensLayer.remove_effect_by_name('ls-island-lens');
            if (rec.root?.get_effect('ls-island-lens'))
                rec.root.remove_effect_by_name('ls-island-lens');
        } catch (_e) {
            // ignore
        }
    }

    _detachAllCardEffects(removeNativeClass = true) {
        for (const rec of this._cardMap.values())
            this._detachCardEffects(rec, removeNativeClass);
    }

    _lensParamsForCard() {
        const c = this._config || {};
        const shimmer = resolveShimmerColors(c);
        return {
            radius: CARD_CORNER_RADIUS,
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

    _syncWeatherGlass() {
        if(!this._toolWrap||!this._tools)return;
        const panel=this._tools.panelActor;
        this._toolWrap.visible=panel.visible;
        const native=this._mode==='expanded'&&panel.visible&&this._tools.activeTool==='weather'&&
            resolveIslandCardStyle(this._config,this._effectiveMode)==='liquid-glass';
        if(!native){
            panel.remove_style_class_name('ls-island-weather-native');
            this._weatherGlassLayer.visible=false;
            if(this._weatherGlassEffect){
                try{this._weatherGlassLayer.remove_effect_by_name('ls-island-weather-glass');this._weatherGlassEffect.destroy();}catch(_e){}
                this._weatherGlassEffect=null;
            }
            return;
        }
        const params=this._backdropParamsForCard(16);
        if(!this._weatherGlassEffect){
            try{
                const effect=new LiquidBackdropGlassEffect(params,()=>{
                    panel.remove_style_class_name('ls-island-weather-native');
                    this._weatherGlassLayer.visible=false;
                });
                this._weatherGlassLayer.add_effect_with_name('ls-island-weather-glass',effect);
                this._weatherGlassEffect=effect;
            }catch(_e){this._weatherGlassEffect=null;}
        }else this._weatherGlassEffect.updateParams(params);
        const supported=Boolean(this._weatherGlassEffect&&!this._weatherGlassEffect.isUnsupported);
        this._weatherGlassLayer.visible=supported;
        if(supported)panel.add_style_class_name('ls-island-weather-native');
        else panel.remove_style_class_name('ls-island-weather-native');
    }

    _syncCardEffects() {
        const style = resolveIslandCardStyle(this._config, this._effectiveMode);
        const wantNativeGlass =
            (this._mode === 'expanded' || this._mode === 'toast') &&
            style === 'liquid-glass';

        if (!wantNativeGlass) {
            this._detachAllCardEffects(true);
            return;
        }

        const backdropParams = this._backdropParamsForCard(CARD_CORNER_RADIUS);
        const lensParams = this._lensParamsForCard();
        const dur = this._config?.springDurationMs ?? 190;
        let idx = 0;
        for (const rec of this._cardMap.values()) {
            const glassTarget = rec.glassLayer;
            const lensTarget = rec.lensLayer || rec.root;
            if (idx >= MAX_SHADER_CARDS || !glassTarget || !lensTarget) {
                this._detachCardEffects(rec, true);
                idx++;
                continue;
            }

            if (!rec.glassEffect) {
                try {
                    const glass = new LiquidBackdropGlassEffect(backdropParams, () => {
                        rec.root?.remove_style_class_name?.(NATIVE_GLASS_CLASS);
                    });
                    glassTarget.add_effect_with_name('ls-island-backdrop-glass', glass);
                    rec.glassEffect = glass;
                } catch (_e) {
                    rec.glassEffect = null;
                }
            } else {
                rec.glassEffect.updateParams(backdropParams);
            }

            if (rec.glassEffect && !rec.glassEffect.isUnsupported)
                rec.root?.add_style_class_name?.(NATIVE_GLASS_CLASS);
            else
                rec.root?.remove_style_class_name?.(NATIVE_GLASS_CLASS);

            if (!rec.lensEffect) {
                try {
                    const lens = new LiquidLensOverlayEffect(lensParams);
                    lens.setDurationMs(dur);
                    lensTarget.add_effect_with_name('ls-island-lens', lens);
                    lens.setHoverTarget(Boolean(rec.root?.hover));
                    rec.lensEffect = lens;
                } catch (_e) {
                    rec.lensEffect = null;
                }
            } else {
                rec.lensEffect.updateParams(lensParams);
                rec.lensEffect.setDurationMs(dur);
            }
            idx++;
        }
    }

    _reconcileCards(cards) {
        const wantIds = new Set(cards.map(c => c.id));
        const animateInsertion=this._overlay?.visible && this._overlay.opacity===255 && !this._overlay.get_transition('scale-x') &&
            this._cardMap.size>0 && !this._draggingCard && !this._replyTarget;
        let motion;
        if(this._replyTarget&&!cards.some(c=>c.id===this._replyTarget.id&&c.agentGeneration===this._replyTarget.agentGeneration)){
            this._replyTarget=null;this._replyEntry.set_text('');this._replyRow.visible=false;
        }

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
                if (animateInsertion && i<3) {
                    motion ??= this._animationSpec(true);
                    if (motion.duration && motion.slide) {
                        rec.root.opacity=0;
                        rec.root.translation_y=-5;
                        rec.root.ease({opacity:255, translation_y:0, duration:Math.min(190,motion.duration),
                            mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
                    }
                }
            } else if (this._stackBox.get_child_at_index(i) !== rec.root) {
                this._stackBox.set_child_at_index(rec.root, i);
            }
            this._updateCardRecord(rec, act);
        }

        this._scrollView.visible = cards.length > 0;

        const showFooter = this._mode === 'expanded' && this._unreadNotifCount > 1;
        this._footerRow.visible = showFooter;
        this._tools?.sync(this._config, this._mode);
        this._syncWeatherGlass();

        this._syncCardEffects();
    }

    _activationOrigin() {
        if (!this._button?.mapped) return null;
        const [x, y] = this._button.get_transformed_position();
        const [width, height] = this._button.get_transformed_size();
        return width > 0 && height > 0 ? {x, y, width, height} : null;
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

    _hasTickingCards() {
        const now = Date.now();
        return [...this._cardMap.values()].some(
            rec => (rec.activity?.playing && rec.activity?.durationMs > 0) ||
                ((rec.activity?.countdownEndMs || 0) > now),
        );
    }

    _syncProgressTimer() {
        if (this._progressTimerId && this._mode !== 'closed' && this._hasTickingCards())
            return;
        if (this._progressTimerId) {
            GLib.source_remove(this._progressTimerId);
            this._progressTimerId = 0;
        }
        if (this._mode === 'closed')
            return;
        if (!this._hasTickingCards())
            return;
        this._progressTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, PROGRESS_MS, () => {
            if (this._mode === 'closed' || !this._hasTickingCards()) {
                this._progressTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            this._updateAllCardProgress();
            if (this._tools?.activeTool === 'pomodoro')
                this._tools.refresh();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _isPointerInsideOverlay() {
        if (!this._overlay?.visible)
            return false;
        const [px, py] = global.get_pointer();
        const [ox, oy] = this._overlay.get_transformed_position();
        const [ow, oh] = this._overlay.get_transformed_size();
        if (ow <= 0 || oh <= 0)
            return false;
        return px >= (ox - 6) && px <= (ox + ow + 6) && py >= (oy - 6) && py <= (oy + oh + 6);
    }

    _cancelToastTimer() {
        if (this._toastTimerId) {
            GLib.source_remove(this._toastTimerId);
            this._toastTimerId = 0;
        }
    }

    _armToastTimer() {
        this._cancelToastTimer();
        if (this._mode !== 'toast')
            return;
        const now = Date.now();
        const hard = this._toastHardDeadlineMs || (now + 8000);
        if (this._replyTarget || this._draggingCard ||
            [...this._cardMap.values()].some(r=>r.activity?.agentInteraction==='form' &&
                r.actionsBox.get_children().some(child=>child instanceof St.Entry && child.clutter_text.has_key_focus()))) {
            this._toastHardDeadlineMs = now + 3000;
            this._toastDwellDeadlineMs = now + 1500;
            this._toastTimerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
                this._toastTimerId = 0;
                this._armToastTimer();
                return GLib.SOURCE_REMOVE;
            });
            return;
        }
        if (now >= hard) {
            this.collapse(false);
            return;
        }
        const pointerInside = Boolean(this._overlay?.hover) || this._isPointerInsideOverlay();
        let nextDelayMs;
        if (pointerInside) {
            nextDelayMs = Math.min(400, Math.max(80, hard - now));
        } else {
            const target = Math.min(hard, Math.max(this._toastDwellDeadlineMs || 0, this._toastLeaveDeadlineMs || 0));
            if (now >= target) {
                this.collapse(false);
                return;
            }
            nextDelayMs = Math.max(150, target - now);
        }
        this._toastTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, nextDelayMs, () => {
            this._toastTimerId = 0;
            this._armToastTimer();
            return GLib.SOURCE_REMOVE;
        });
    }

    _scheduleToastHide(delayMs, hardDeadlineMs = 0) {
        const now = Date.now();
        this._toastDwellDeadlineMs = now + Math.max(400, delayMs);
        this._toastLeaveDeadlineMs = 0;
        this._toastHardDeadlineMs = hardDeadlineMs || (now + Math.max(4000, delayMs * 2));
        this._armToastTimer();
    }

    _schedulePostLayoutReposition() {
        if (this._repositionIdleId) {
            GLib.source_remove(this._repositionIdleId);
            this._repositionIdleId = 0;
        }
        this._repositionIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._repositionIdleId = 0;
            if (this._mode !== 'closed' && this._overlay?.visible)
                this._positionOverlay();
            return GLib.SOURCE_REMOVE;
        });
    }

    _positionOverlay() {
        if (!this._overlay)
            return;
        const layout=Main.layoutManager;
        if(!this._overlayTarget) {
            const strategy=this._config?.islandOverlayMonitor;
            const index=strategy==='focus'?global.display.focus_window?.get_monitor():null;
            this._overlayTarget=(strategy==='pointer'?layout.currentMonitor:layout.monitors?.[index])
                ?? layout.primaryMonitor ?? layout.currentMonitor;
        }
        const monitor=this._overlayTarget;
        if (!monitor)
            return;
        const panelH = Math.max(28, Math.round(Main.panel?.height || 32));
        const cardH = Math.max(64, Math.min(160, Number(this._config?.islandCardHeight) || 104));
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor || 1;
        const workArea = layout.getWorkAreaForMonitor?.(monitor.index) || monitor;
        const records = [...this._cardMap.values()];
        const hasManaged = records.some(rec => rec.adaptive);
        const primary = monitor.index === layout.primaryMonitor?.index;
        const {left, width, top, bottom} = islandBounds(monitor, workArea, primary ? panelH : 0);
        // On a short monitor, reserve the visible surface for the selected
        // weather tool. Notification records stay intact and reappear on close.
        const focusWeather=(bottom-top)/scale<460 && this._mode==='expanded' && this._tools?.activeTool==='weather';
        if(focusWeather||this._weatherHadStackPriority){
            const visible=!focusWeather&&this._cardMap.size>0;
            if (this._scrollView.visible!==visible)this._scrollView.visible=visible;
            const footer=visible&&this._mode==='expanded'&&this._unreadNotifCount>1;
            if (this._footerRow.visible!==footer)this._footerRow.visible=footer;
        }
        this._weatherHadStackPriority=focusWeather;

        const chrome = [this._tools?.stripActor, this._toolWrap, this._replyRow, this._footerRow]
            .filter(actor => actor?.visible);
        const extras = hasManaged ? chrome.reduce((sum, actor) =>
            sum + Math.ceil(actor.get_preferred_height(-1)[1] / scale) + 6, 0) : (this._footerRow?.visible ? 44 : 14);
        const maxScroll = Math.round(cardH * 4 + 68);
        const availableHeight = Math.floor((bottom - top - 24) / scale) - extras;
        const scrollHeight = hasManaged ? Math.max(1, Math.min(maxScroll, availableHeight))
            : Math.max(160, Math.min(maxScroll, availableHeight));
        const stackBudget = scrollHeight - 44;
        const {cardW, overlayW: logicalOverlayW} = islandPopupGeometry(this._config?.islandCardWidth, width, scale);
        const overlayW = logicalOverlayW * scale;
        for (const rec of records) {
            const actorWidth = cardW * scale;
            if (rec.assignedWidth !== actorWidth) {
                // Apply the outer actor width, so the CSS rim (or absence of it)
                // cannot introduce a 2px discrepancy between two card types.
                rec.root.set_width(actorWidth);
                rec.assignedWidth = actorWidth;
            }
            if (!rec.adaptive && !rec.progressRow) {
                const layout = fileCardLayout(rec.activity, cardW);
                if (layout.compact !== rec.last.compactFile) {
                    rec.last.compactFile = layout.compact;
                    if (layout.compact) rec.root.add_style_class_name('ls-file-compact');
                    else rec.root.remove_style_class_name('ls-file-compact');
                }
                if (layout.download !== rec.last.fileTitle) {
                    rec.last.fileTitle = layout.download;
                    rec.titleLabel.clutter_text.ellipsize = layout.download
                        ? Pango.EllipsizeMode.MIDDLE : Pango.EllipsizeMode.END;
                }
                rec.tagLabel.visible = Boolean(rec.last.tag) && !layout.hideTag;
            }
            if (rec.progressRow) {
                if (cardW < 480) rec.root.add_style_class_name('ls-transfer-narrow');
                else rec.root.remove_style_class_name('ls-transfer-narrow');
            }
            if (!rec.adaptive) continue;
            if (rec.compactProgress?.box.visible) {
                rec.compactProgress.limitNote(Math.max(24, stackBudget - 96), (cardW - 38) * scale);
            } else {
                const innerWidth = Math.max(1, (cardW - 72) * scale);
                if (rec.midRow.visible) fitManagedText(rec.subLabel, innerWidth - 2 * scale);
                const nonTitleWidth = rec.bodyBtn.get_children().slice(1).reduce((sum, actor) =>
                    sum + (actor.visible ? Math.min(actor.get_preferred_width(-1)[1],
                        (actor === rec.tagLabel ? 106 : 30) * scale) + 8 * scale : 0), 0);
                fitManagedText(rec.titleLabel, innerWidth - nonTitleWidth,
                    Math.ceil((Number(this._config?.islandCardFontSize) || 18) * 3.1 * scale));
                for (const row of rec.agentRows.get_children()) {
                    if (row instanceof St.Label) {
                        fitManagedText(row, innerWidth - 2 * scale);
                    } else if (row.has_style_class_name?.('ls-island-agent-metric')) {
                        const [left, right] = row.get_children();
                        if (right?.has_style_class_name('ls-agent-stable-percent')) {
                            fitManagedText(left, innerWidth - 56 * scale);
                        } else {
                            fitManagedText(left, (innerWidth - 10 * scale) / 2);
                            fitManagedText(right, (innerWidth - 10 * scale) / 2);
                        }
                    }
                }
                for (const actor of rec.actionsBox.get_children()) {
                    if (actor.has_style_class_name?.('ls-agent-option'))
                        fitManagedText(actor.get_child(), innerWidth - 20 * scale);
                }
                const height = actor => actor.visible ? actor.get_preferred_height(innerWidth)[1] / scale : 0;
                // Keep the header and action buttons outside a long body's scroll region.
                const essentials = Math.ceil(height(rec.bodyBtn) + height(rec.actionsBox)) + 32;
                const naturalBodyH = Math.ceil(height(rec.subLabel) + height(rec.agentRows) + height(rec.progressHit));
                const font = Math.max(12, Math.min(26, Number(this._config?.islandCardFontSize) || 18));
                // On a very short screen, the outer stack can scroll the whole
                // card. Do not shrink a real prompt to a zero-height viewport.
                const minBodyH = rec.agentScroll.visible ? Math.min(naturalBodyH, Math.max(42, Math.ceil(font * 1.9))) : 0;
                const maxBodyH = Math.max(24, minBodyH, stackBudget - essentials);
                const bodyCss = 'min-height: ' + minBodyH + 'px; max-height: ' + maxBodyH + 'px;';
                if (rec.agentScroll.get_style() !== bodyCss) rec.agentScroll.set_style(bodyCss);
            }
        }
        if (this._scrollView && this._scrollHeightLimit !== scrollHeight) {
            this._scrollHeightLimit = scrollHeight;
            this._scrollView.set_style('max-height: ' + scrollHeight + 'px;');
        }
        if (Math.round(this._overlay.get_width()) !== Math.round(overlayW))
            this._overlay.set_width(overlayW);

        const [bx] = this._button.get_transformed_position();
        const [bw] = this._button.get_transformed_size();
        const monCenterX = monitor.x + monitor.width / 2;
        const pos = this._config?.islandPosition || 'center';
        const buttonX = bx + bw / 2;
        const useButton = primary && bw > 20 && (pos !== 'center' || Math.abs(buttonX - monCenterX) <= 80);
        const {x, pivot} = islandAnchor(left, width, overlayW, useButton ? buttonX : monCenterX);
        this._overlay.set_pivot_point(pivot, 0);
        this._overlay.set_position(x, top);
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
                if(this._tools?.activeTool && !this._autoWeather) {
                    this._tools.closeTool();
                    this._tools.sync(this._config,'expanded');
                    this._syncWeatherGlass();
                    this._positionOverlay();
                } else this.collapse(false);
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
                        this._callbacks.onTogglePlay?.(this._activity?.busName,this._activity?.owner);
                        return Clutter.EVENT_STOP;
                    }
                    if (btn === Clutter.BUTTON_SECONDARY) {
                        this._callbacks.onRaiseApp?.(this._activity,this._activationOrigin());
                        this.collapse(false);
                        return Clutter.EVENT_STOP;
                    }
                    this.collapse(false);
                    return Clutter.EVENT_STOP;
                }
                if (!this._overlay?.contains(targetActor)) {
                    const hoverOpened = this._hoverOpened || this._externalOpened;
                    this.collapse(false);
                    return hoverOpened ? Clutter.EVENT_PROPAGATE : Clutter.EVENT_STOP;
                }
            }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    _cancelHoverClose() {
        if (this._hoverCloseId) {
            GLib.Source.remove(this._hoverCloseId);
            this._hoverCloseId = 0;
        }
    }

    _pointerOnPill() {
        if (!this._button?.mapped)
            return false;
        const [x, y] = global.get_pointer();
        const [bx, by] = this._button.get_transformed_position();
        const [bw, bh] = this._button.get_transformed_size();
        return x >= bx && x <= bx + bw && y >= by && y <= by + bh;
    }

    _syncHoverExpansion() {
        this._cancelHoverClose();
        if (this._destroyed || this._config?.islandExpandTrigger === 'click' ||
            !this._config?.islandEnabled || Main.overview?.visible || Main.sessionMode?.isLocked)
            return;
        if (this._button?.hover || this._pointerOnPill()) {
            if (this._mode === 'closed' && (this._activities.length || this._config.islandIdleStyle==='weather'))
                this.expand(false, true);
            return;
        }
        if (this._mode !== 'expanded' || !this._hoverOpened || this._overlay?.hover)
            return;
        const grace = Math.max(0, this._hoverGraceUntil - GLib.get_monotonic_time() / 1000);
        this._hoverCloseId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, Math.max(350, Math.ceil(grace)), () => {
            this._hoverCloseId = 0;
            if (this._mode === 'expanded' && this._hoverOpened &&
                !this._button?.hover && !this._pointerOnPill() && !this._overlay?.hover && !this._isPointerInsideOverlay() &&
                !this._draggingCard && !this._replyTarget && (!this._tools?.activeTool || (this._autoWeather && this._tools.activeTool==='weather')))
                this.collapse(false);
            return GLib.SOURCE_REMOVE;
        });
    }

    _cancelReveal() {
        this._revealSerial++;
        if (this._revealId) {
            GLib.Source.remove(this._revealId);
            this._revealId = 0;
        }
    }

    _revealOverlay(reversing = false) {
        this._cancelReveal();
        const overlay = this._overlay;
        const spec = this._animationSpec(true);
        const serial = this._revealSerial;
        overlay.remove_all_transitions();
        // _positionOverlay owns the pivot, including clamped and off-centre islands.
        // Start hidden before mapping, never paint a fully opaque stale frame.
        if (!reversing) {
            overlay.opacity = 0;
            overlay.set_scale(spec.scaleX, spec.scaleY);
            overlay.translation_y = spec.offset;
        }
        this._positionOverlay();
        this._setOverlayInteractive(true);
        overlay.visible = true;
        this._hoverGraceUntil = GLib.get_monotonic_time() / 1000 + spec.duration + 400;
        this._revealId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._revealId = 0;
            if (this._destroyed || serial !== this._revealSerial || this._mode === 'closed' || !overlay.visible)
                return GLib.SOURCE_REMOVE;
            this._positionOverlay();
            // Opacity is deliberately monotonic, even for the elastic preset.
            overlay.ease({opacity: 255, duration: spec.opacityMs, mode: Clutter.AnimationMode.EASE_OUT_CUBIC});
            overlay.ease({scale_x: 1, scale_y: 1, translation_y: 0,
                duration: spec.duration, mode: spec.mode,
                onComplete: () => {
                    if (serial === this._revealSerial && this._mode === 'expanded') {
                        this._updateAllCardProgress();
                        this._syncHoverExpansion();
                    }
                }});
            return GLib.SOURCE_REMOVE;
        });
    }

    _animationSpec(opening) {
        const lowPower=this._config?.batteryAnimation || ['paused','eco-css'].includes(this._effectiveMode);
        const spec=overlayMotion(this._config,opening,this._button?.get_width(),lowPower, this._overlay?.get_width());
        spec.mode=spec.spring ? Clutter.AnimationMode.EASE_OUT_BACK :
            opening ? Clutter.AnimationMode.EASE_OUT_QUART : Clutter.AnimationMode.EASE_IN_OUT_QUAD;
        return spec;
    }

    _stopIdleAnimation() {
        this._idleAnimationKey = '';
        if (this._idleTickId) {
            GLib.Source.remove(this._idleTickId);
            this._idleTickId = 0;
        }
        if (this._idleDecoration) {
            this._idleDecoration.remove_all_transitions();
            this._idleDecoration.translation_x = 0;
            this._idleDecoration.opacity = 255;
            this._idleDecoration.visible = false;
        }
        if (this._whale)
            this._whale.visible = false;
        if (this._pillLabel)
            this._pillLabel.visible = true;
    }

    _syncIdleAnimation() {
        const style = normalizeIdleStyle(this._config?.islandIdleStyle);
        const idle = !this._destroyed && this._config?.islandEnabled && !this._activity && this._mode === 'closed' &&
            this._button?.mapped && !Main.overview?.visible && !Main.sessionMode?.isLocked;
        const moving = idle && !Main.layoutManager.primaryMonitor?.inFullscreen && !this._config?.reduceMotion && !['paused', 'eco-css'].includes(this._effectiveMode);
        const width = Math.round(this._pillViewport?.get_width() || 0);
        const height = Math.round(this._pillViewport?.get_height() || 0);
        if (!idle || width < 45 || height < 10 || !['whale', 'wave'].includes(style)) {
            if (this._idleAnimationKey)
                this._stopIdleAnimation();
            return;
        }
        const period = this._config?.islandWhalePeriodSec || 46;
        const interval = this._config?.batteryAnimation ? 200 : 100;
        const key = [style,width,height,moving,period,interval].join(':');
        if (this._idleAnimationKey === key)
            return;
        this._stopIdleAnimation();
        this._stopPillMarquee();
        this._idleAnimationKey = key;
        this._pillLabel.visible = false;
        if (style === 'whale') {
            const actor = this._whale;
            actor.set_position(0,0);
            actor.set_size(36,22);
            actor.visible = true;
            const started = GLib.get_monotonic_time() / 1000 - period * 250;
            const frame = () => {
                if (this._idleAnimationKey !== key || this._destroyed)
                    return GLib.SOURCE_REMOVE;
                const p = moving ? whaleFrame(GLib.get_monotonic_time()/1000-started,width,height,36,22,period) :
                    {x:(width-36)/2,y:(height-22)/2,facing:1};
                actor.translation_x = p.x;
                actor.translation_y = p.y;
                actor.scale_x = p.facing;
                return GLib.SOURCE_CONTINUE;
            };
            frame();
            // 10 Hz transform updates; no per-frame shader or layout changes.
            if (moving)
                this._idleTickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, interval, frame);
            return;
        }
        const actor = this._idleDecoration;
        actor.text = '·  ◦  ●  ◦  ·';
        actor.set_style('color: #78D9EC;');
        actor.visible = true;
        const [,w] = actor.get_preferred_width(-1);
        const [,h] = actor.get_preferred_height(-1);
        actor.set_position(Math.round((width-w)/2), Math.round((height-h)/2));
        if (moving) {
            const start = GLib.get_monotonic_time();
            this._idleTickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 200, () => {
                if (this._idleAnimationKey !== key || this._destroyed)
                    return GLib.SOURCE_REMOVE;
                actor.opacity = Math.round(185+70*Math.cos((GLib.get_monotonic_time()-start)/1000000*Math.PI/4));
                return GLib.SOURCE_CONTINUE;
            });
        }
    }

    toggleExpanded() {
        if (this._mode === 'expanded') {
            if (this._revealId)
                return;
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
        const reversing = wasClosed && this._overlay?.visible;
        this._mode = 'toast';
        this._stopIdleAnimation();
        this._cancelHoverClose();
        this._disconnectStageEvents();
        this._releaseModal();

        const cards = this._cardsForCurrentMode();
        if (cards.length === 0) {
            this.collapse(true);
            return;
        }

        this._reconcileCards(cards);
        this._positionOverlay();

        if (wasClosed)
            this._revealOverlay(reversing);
        else
            this._setOverlayInteractive(true);

        const hasPinned = cards.some(c => c.isPinned);
        const baseMs = Math.max(2, Math.min(12, Number(this._config?.islandToastDurationSec) || 4)) * 1000;
        // Interactive questions need time to read; normal notification timing is unchanged.
        const hasQuestion=cards.some(c=>c.agentInteraction||c.agentGeneration&&c.actions?.length);
        const durMs = hasQuestion ? Math.max(baseMs,12000) : hasPinned ? Math.min(14000, baseMs + 2500) : baseMs;
        this._scheduleToastHide(durMs, Date.now() + Math.max(12000, durMs * 2));
        this._schedulePostLayoutReposition();
        this._syncProgressTimer();
        this._callbacks.onViewModeChanged?.();
    }

    showOsd({iconName, gicon, label, level, maxLevel, kind, active} = {}) {
        if (!this._osdOverlay || !this._config?.islandEnabled || this._config?.islandEnableOsd === false)
            return;
        if (this._mode === 'expanded')
            return;
        if (gicon) {
            this._osdIcon.gicon = gicon;
        } else {
            this._osdIcon.gicon = null;
            this._osdIcon.icon_name = iconName || 'audio-volume-high-symbolic';
        }
        const titles = {
            volume: '系统音量',
            brightness: '屏幕亮度',
            kbd: '键盘背光',
            mic: '麦克风',
            capslock: label || '大写锁定',
            numlock: label || '数字锁定',
        };
        this._osdLabel.clutter_text.set_text(label || titles[kind] || '系统调节');

        const isLock = kind === 'capslock' || kind === 'numlock';
        if (isLock) {
            this._osdTrack.visible = false;
            this._osdVal.clutter_text.set_text(active ? '开启' : '关闭');
        } else if (Number.isFinite(level)) {
            const normMax = maxLevel && maxLevel > 0 ? maxLevel : 1;
            const frac = Math.max(0, Math.min(1, level / normMax));
            this._osdTrack.visible = true;
            const barW = Math.max(80, Math.round(this._osdTrack.get_width() || 170));
            this._osdFill.set_width(Math.round(barW * frac));
            this._osdVal.clutter_text.set_text(`${Math.round(frac * 100)}%`);
        } else {
            this._osdTrack.visible = false;
            this._osdVal.clutter_text.set_text('');
        }

        this._osdActive = true;
        this._positionOsd();
        this._syncOsdGlass(true);
        this._osdOverlay.remove_all_transitions();
        this._osdOverlay.visible = true;
        this._osdOverlay.opacity = 255;
        if (this._osdRepositionIdleId)
            GLib.source_remove(this._osdRepositionIdleId);
        this._osdRepositionIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._osdRepositionIdleId = 0;
            if (this._osdActive && this._osdOverlay?.visible)
                this._positionOsd();
            return GLib.SOURCE_REMOVE;
        });
        if (this._osdTimerId)
            GLib.source_remove(this._osdTimerId);
        this._osdTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, OSD_HIDE_MS, () => {
            this._osdTimerId = 0;
            if (!this._osdOverlay)
                return GLib.SOURCE_REMOVE;
            this._osdOverlay.ease({
                opacity: 0,
                duration: Math.min(145, this._animationSpec(false).duration),
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => {
                    if (this._osdTimerId === 0 && this._osdOverlay) {
                        this._osdActive = false;
                        this._osdOverlay.visible = false;
                        this._syncOsdGlass(false);
                    }
                },
            });
            return GLib.SOURCE_REMOVE;
        });
    }

    openQuickTool(toolId, external=false) {
        if(!external||this._tools?.activeTool!==toolId)
            this._tools?.openTool(toolId);
        if (this._mode !== 'expanded')
            this.expand(true,false,external);
        else
            this._positionOverlay();
    }

    refreshToolPanel() {
        if (this._mode === 'expanded') {
            this._tools?.sync(this._config, 'expanded');
            this._syncWeatherGlass();
        }
    }

    showPinnedScreenshot(filePath) {
        this._tools?.showPinnedScreenshot(filePath);
    }

    expand(allowEmpty = false, hoverOpened = false, externalOpened = false) {
        const autoWeather = !this._activities.length && this._config?.islandIdleStyle==='weather' && !this._tools?.activeTool;
        if (!this._activities.length && !allowEmpty && !this._tools?.activeTool && !autoWeather)
            return;
        if (this._mode === 'expanded')
            return;

        this._hideOsdImmediate();

        const fromToast = this._mode === 'toast' && this._overlay?.visible;
        const reversing = this._mode === 'closed' && this._overlay?.visible;
        this._mode = 'expanded';
        this._hoverOpened = hoverOpened;
        this._externalOpened = externalOpened;
        this._autoWeather = autoWeather;
        this._cancelHoverClose();
        this._stopIdleAnimation();
        this._toastIds = [];
        this._cancelToastTimer();
        this._callbacks.onExpandRefresh?.();

        if(autoWeather)this._tools?.showWeather(this._config);
        this._reconcileCards(this._cardsForCurrentMode());
        this._positionOverlay();

        if (fromToast) {
            // Preserve the ongoing toast transition and glass actors.
            this._setOverlayInteractive(true);
        } else {
            this._revealOverlay(reversing);
        }

        if (!hoverOpened && !externalOpened)
            this._acquireModal();
        this._connectStageEvents();
        this._schedulePostLayoutReposition();
        this._syncProgressTimer();
        this._callbacks.onViewModeChanged?.();
    }

    collapse(immediate = false) {
        const prevMode = this._mode;
        this._overlayTarget=null;
        this._mode = 'closed';
        this._hoverOpened = false;
        this._externalOpened = false;
        this._autoWeather = false;
        this._cancelHoverClose();
        this._cancelReveal();
        this._toastIds = [];
        this._draggingCard = null;
        this._replyTarget = null;
        if (this._repositionIdleId) {
            GLib.source_remove(this._repositionIdleId);
            this._repositionIdleId = 0;
        }
        if (this._replyEntry)
            this._replyEntry.set_text('');
        if (this._replyRow)
            this._replyRow.visible = false;
        this._tools?.closeTool();
        this._tools?.sync(this._config, 'closed');
        this._syncWeatherGlass();
        this._cancelToastTimer();
        if (this._progressTimerId) {
            GLib.source_remove(this._progressTimerId);
            this._progressTimerId = 0;
        }
        this._disconnectStageEvents();
        this._releaseModal();
        if (immediate) {
            this._detachAllCardEffects(true);
        } else {
            for (const rec of this._cardMap.values())
                rec.lensEffect?.setHoverTarget(false);
        }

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
            this._syncIdleAnimation();
            if (prevMode !== 'closed')
                this._callbacks.onViewModeChanged?.();
            return;
        }

        const spec = this._animationSpec(false);
        const serial = this._revealSerial;
        if (spec.slide)
            this._overlay.ease({opacity: 0, duration: spec.opacityMs, mode: Clutter.AnimationMode.EASE_IN_QUAD});
        this._overlay.ease({
            ...(!spec.slide ? {opacity: 0} : {}),
            scale_x: spec.scaleX,
            scale_y: spec.scaleY,
            translation_y: spec.offset,
            duration: spec.duration,
            mode: spec.mode,
            onComplete: () => {
                if (serial === this._revealSerial && this._mode === 'closed' && this._overlay) {
                    this._overlay.visible = false;
                    this._overlay.translation_y = 0;
                    this._overlay.set_scale(1.0, 1.0);
                    this._reconcileCards([]);
                    this._syncIdleAnimation();
                }
            },
        });
        this._callbacks.onViewModeChanged?.();
    }

    _stopPillMarquee() {
        if (this._marqueeIdleId) {
            GLib.source_remove(this._marqueeIdleId);
            this._marqueeIdleId = 0;
        }
        if (this._marqueeTimerId) {
            GLib.source_remove(this._marqueeTimerId);
            this._marqueeTimerId = 0;
        }
        if (this._pillLabel) {
            this._pillLabel.remove_all_transitions();
            this._pillLabel.translation_x = 0;
        }
    }

    _scheduleMarqueeSync() {
        if (this._destroyed || !this._container?.visible || this._marqueeIdleId)
            return;
        this._marqueeIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._marqueeIdleId = 0;
            if (!this._destroyed && this._container?.visible)
                this._syncPillMarquee();
            return GLib.SOURCE_REMOVE;
        });
    }

    _runMarqueeCycle(overflow, labelY) {
        if (this._marqueeTimerId) {
            GLib.source_remove(this._marqueeTimerId);
            this._marqueeTimerId = 0;
        }
        if (this._destroyed || !this._pillLabel || !this._container?.visible || !this._config?.islandLyricMarquee ||
            this._config?.reduceMotion || this._button?.hover || this._button?.pressed)
            return;
        const speedPxPerMs = 0.042;
        const duration = Math.max(1400, Math.round(overflow / speedPxPerMs));
        this._marqueeTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1100, () => {
            this._marqueeTimerId = 0;
            if (this._destroyed || !this._pillLabel || !this._container?.visible || this._button?.hover || this._button?.pressed)
                return GLib.SOURCE_REMOVE;
            this._pillLabel.set_position(0, labelY);
            this._pillLabel.translation_x = 0;
            this._pillLabel.ease({
                translation_x: -overflow,
                duration,
                mode: Clutter.AnimationMode.LINEAR,
                onComplete: () => {
                    if (this._destroyed || !this._pillLabel || !this._container?.visible)
                        return;
                    this._marqueeTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 950, () => {
                        this._marqueeTimerId = 0;
                        if (this._destroyed || !this._pillLabel)
                            return GLib.SOURCE_REMOVE;
                        this._pillLabel.translation_x = 0;
                        this._runMarqueeCycle(overflow, labelY);
                        return GLib.SOURCE_REMOVE;
                    });
                },
            });
            return GLib.SOURCE_REMOVE;
        });
    }

    _syncPillMarquee() {
        if (this._idleAnimationKey)
            return;
        if (!this._pillLabel || !this._pillViewport || this._destroyed || !this._container?.visible)
            return;
        this._stopPillMarquee();

        const viewW = Math.floor(this._pillViewport.get_width() || 0);
        const [, natW] = this._pillLabel.clutter_text.get_preferred_width(-1);
        const [, natH] = this._pillLabel.clutter_text.get_preferred_height(-1);
        const viewH = Math.max(Math.floor(this._pillViewport.get_height() || 0), Math.ceil(natH), 18);
        if (Math.floor(this._pillViewport.get_height() || 0) < viewH)
            this._pillViewport.set_height(viewH);
        const labelY = Math.round(Math.max(0, (viewH - natH) / 2));

        // Wait for notify::allocation when viewport is not yet laid out (avoid idle polling)
        if (viewW <= 8)
            return;

        const wantMarquee = this._config?.islandLyricMarquee !== false && !this._config?.reduceMotion &&
            (this._activity || this._config?.islandIdleStyle!=='weather');
        const overflow = Math.ceil(natW) - viewW;
        if (!wantMarquee || overflow <= 2) {
            this._pillLabel.clutter_text.ellipsize = !wantMarquee && overflow > 2
                ? Pango.EllipsizeMode.END
                : Pango.EllipsizeMode.NONE;
            const drawW = Math.min(viewW, Math.ceil(natW));
            this._pillLabel.set_width(Math.max(0, drawW));
            const centeredX = overflow > 2 ? 0 : Math.round(Math.max(0, (viewW - natW) / 2));
            this._pillLabel.set_position(centeredX, labelY);
            this._pillLabel.translation_x = 0;
            return;
        }

        this._pillLabel.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        this._pillLabel.set_width(Math.ceil(natW));
        this._pillLabel.set_position(0, labelY);
        this._pillLabel.translation_x = 0;
        if (this._container?.visible && !this._button?.hover && !this._button?.pressed)
            this._runMarqueeCycle(overflow, labelY);
    }

    _applyPillUi({config, activity, unreadNotifCount}) {
        if (!activity)
            return;
        const last = this._lastRendered;
        const followAccent = config.islandFollowAccent !== false;
        const accent = (followAccent && activity.accentHex) ? activity.accentHex : '#57D7E8';
        const idle = activity.kind === 'idle';
        const solar = idle && activity.idleStyle==='weather';
        const phase = solarPhase(activity.weather);
        const palette = solarPalette[phase];
        const edge = (actor,id,color) => {
            const val = weatherEdge(id,activity.weather);
            actor.visible=solar&&id!=='none';
            actor.solarLabel.text=val;
            const icon=actor.solarIcon;
            if(this._solarFiles[id])icon.gicon=this._solarFiles[id];
            else {icon.gicon=null;icon.icon_name={wind:'weather-windy-symbolic',humidity:'weather-showers-symbolic',feels:'weather-clear-symbolic'}[id]||'weather-clear-symbolic';}
            actor.set_style('color: '+color+';');
        };
        edge(this._solarLeft,config.islandWeatherLeft||'sunrise',palette[2]);
        edge(this._solarRight,config.islandWeatherRight||'sunset',palette[3]);
        if(solar&&activity.weather?.description&&phase!=='neutral'){
            activity.iconName=weatherIcon(activity.weather.description,phase==='night');
            activity.iconColor=idleWeatherColor(activity.iconName);
        }
        const fullWidthIdle = idle && ['whale','wave','signature'].includes(activity.idleStyle);
        this._smCoverWrap.visible = !fullWidthIdle;
        const progressValue = agentProgressValue(activity);
        this._pillMeter.update(progressValue, followAccent ? activity.accentHex : '');
        this._statusDot.visible = !idle && progressValue === null;
        this._smFallbackIcon.set_style(activity.iconColor ? `color: ${activity.iconColor};` : '');
        this._pillLabel.visible = !this._idleAnimationKey;
        const isDark = this._isDarkScheme();

        const pillText = activity.lyric || activity.title || 'Liquid Shell';
        const marqueeKey = `${config.islandLyricMarquee !== false}:${Boolean(config.reduceMotion)}:${config.islandCompactMaxWidth || 280}:${config.islandPillFontSize || 14}`;
        if (last.pillText !== pillText || last.marqueeKey !== marqueeKey) {
            last.pillText = pillText;
            last.marqueeKey = marqueeKey;
            this._pillLabel.clutter_text.set_text(pillText);
            this._scheduleMarqueeSync();
        }

        const wantGlow = Boolean(activity.playing && config.islandPillGlow !== false);
        const pillGlowCss = solar && config.islandWeatherSolarTint!==false ?
            'background-gradient-direction: horizontal; background-gradient-start: '+palette[0]+'; background-gradient-end: '+palette[1]+';' :
            wantGlow ? computePillGlowCss(accent, isDark) : '';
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
                this._unreadBadgeLabel.clutter_text.set_text(badgeText);
            }
        }

        const textColor = activity.textColor || (followAccent && activity.accentHex ? accent : '');
        const fontWeight = activity.bold ? 'font-weight: bold;' : '';
        const textStyle = (textColor ? `color: ${textColor};` : '') + fontWeight;
        if (last.pillTextStyle !== textStyle) {
            last.pillTextStyle = textStyle;
            this._applyColorToLabel(this._pillLabel, textColor);
            this._pillLabel.set_style(textStyle);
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
        this._syncPrivacyDot();
    }

    render({config, effectiveMode, activity, pillPresentation = null, idleActivity = null, activities, unreadNotifCount, isClockRelocated}) {
        this._config = config || {};
        this._effectiveMode = effectiveMode || 'touch-only';
        this._activity = activity || null;
        this._activities = Array.isArray(activities)
            ? activities
            : (activity ? [activity] : []);
        this._unreadNotifCount = unreadNotifCount || 0;
        if (this._osdActive && this._osdOverlay?.visible &&
            this._config.islandEnabled && this._config.islandEnableOsd !== false) {
            this._syncOsdGlass(true);
        } else if (this._osdOverlay?.visible) {
            this._hideOsdImmediate();
        }

        if (this._draggingCard) {
            const match = this._activities.find(a => a.id === this._draggingCard.id);
            const sameTarget = Boolean(
                match &&
                (match.busName || '') === this._draggingCard.busName &&
                (match.owner || '') === this._draggingCard.owner &&
                (match.trackId || '') === this._draggingCard.trackId &&
                match.canSeek !== false &&
                match.durationMs > 0,
            );
            if (!sameTarget)
                this._finishScrub(false);
        }

        const pillActivity = pillPresentation || this._activity || idleActivity;
        if (this._activity && this._idleAnimationKey)
            this._stopIdleAnimation();
        if(this._autoWeather && (this._activity || this._config.islandIdleStyle!=='weather'))
            this.collapse(true);
        if (!this._config.islandEnabled || !pillActivity) {
            this._stopIdleAnimation();
            this._cancelHoverClose();
            this._toastIds = [];
            this._pendingPillUpdate = null;
            if (this._container)
                this._container.visible = false;
            this._stopPillMarquee();
            if (this._mode !== 'closed')
                this.collapse(true);
            return;
        }

        this._place(this._config.islandPosition, isClockRelocated);
        this._container.visible = true;
        if (this._button && this._button.opacity !== 255)
            this._button.opacity = 255;

        const pillPayload = {
            config: this._config,
            activity: pillActivity,
            unreadNotifCount: this._unreadNotifCount,
        };
        if (this._button?.pressed) {
            this._pendingPillUpdate = pillPayload;
        } else {
            this._pendingPillUpdate = null;
            this._applyPillUi(pillPayload);
        }

        this._syncIdleAnimation();
        if (this._mode !== 'closed') {
            const cards = this._cardsForCurrentMode();
            if (cards.length === 0 && !(this._mode === 'expanded' && this._tools?.activeTool)) {
                this.collapse(true);
            } else {
                this._reconcileCards(cards);
                this._positionOverlay();
                this._syncProgressTimer();
            }
        }
    }

    destroy() {
        this._destroyed = true;
        this._cancelReveal();
        this._cancelHoverClose();
        this._stopIdleAnimation();
        this._stopPillMarquee();
        this.collapse(true);
        this._hideOsdImmediate();
        if (this._osdOverlay) {
            Main.layoutManager.removeChrome(this._osdOverlay);
            this._osdOverlay.destroy();
            this._osdOverlay = null;
        }
        this._osdGlassLayer = null;
        this._osdGlassEffect = null;
        this._tools?.destroy();
        this._tools = null;
        if(this._monitorsId) Main.layoutManager.disconnect(this._monitorsId);
        if(this._fullscreenId) global.display.disconnect(this._fullscreenId);
        this._monitorsId=this._fullscreenId=0;
        if (this._overviewHiddenSigId && Main.overview) {
            Main.overview.disconnect(this._overviewHiddenSigId);
            this._overviewHiddenSigId = 0;
        }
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
        this._pillMeter = null;
        this._pillRoot = null;
        this._cardMap.clear();
        this._activity = null;
        this._activities = [];
        this._toastIds = [];
        this._lastRendered = {};
    }
}
