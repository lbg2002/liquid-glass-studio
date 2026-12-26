import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { parseRgbaColor, resolveShimmerColors } from '../shared/presets.js';
import { islandPopupGeometry, ISLAND_STACK_SIDE_PADDING } from '../island/islandLogic.js';

export class DynamicStyle {
    constructor() {
        this._cacheDir = GLib.build_filenamev([GLib.get_user_cache_dir(), 'liquid-glass-studio']);
        this._cssPath = GLib.build_filenamev([this._cacheDir, 'dynamic.css']);
        this._loadedCss = null;
        this._loadedFile = null;
        this._loadedTheme = null;
        this._lastConfig = null;
        this._lastEffectiveMode = 'touch-only';
        this._applying = false;
        this._interfaceSettings = new Gio.Settings({ schema_id: 'org.gnome.desktop.interface' });
        this._themeContext = St.ThemeContext.get_for_stage(global.stage);
        this._themeChangedId = this._themeContext.connect('changed', () => {
            if (this._applying || !this._lastConfig)
                return;
            if (this._lastEffectiveMode === 'paused' && this._lastConfig.islandEnabled === false)
                return;
            const curTheme = this._themeContext.get_theme();
            if (curTheme && curTheme !== this._loadedTheme) {
                this.apply(this._lastConfig, this._lastEffectiveMode);
                Main.panel?.queue_relayout?.();
            }
        });
        this._schemeChangedId = this._interfaceSettings.connect('changed::color-scheme', () => {
            if (!this._applying && this._lastConfig)
                this.apply(this._lastConfig, this._lastEffectiveMode);
        });
    }

    _isDarkMode() {
        try {
            return this._interfaceSettings.get_string('color-scheme') === 'prefer-dark';
        } catch (_e) {
            return false;
        }
    }

    _buildIslandCss(config, effectiveMode, tokens) {
        if (config.islandEnabled === false)
            return '';
        const {
            dark, surfaceIsDark, rimHighlight, rimSide, rimBottom, rimShimmer,
            cardSurface, spec, durationMs, fgPrimary, fgMuted,
            chipBg, chipHoverBg, trackBg, r255, g255, b255, ta,
        } = tokens;
        const paused = effectiveMode === 'paused';
        const monitorW = Math.round(Main.layoutManager?.primaryMonitor?.width || global.stage?.get_width?.() || 1920);
        const {cardW, overlayW} = islandPopupGeometry(config.islandCardWidth, monitorW, this._themeContext.scale_factor);
        const pillW = Math.max(160, Math.min(480, Number(config.islandCompactMaxWidth) || 280));
        const pillH = Math.max(22, Math.min(40, Number(config.islandPillHeight) || 30));
        const pillFontPx = Math.max(11, Math.min(20, Number(config.islandPillFontSize) || 15));
        const pillCoverSz = Math.max(16, Math.min(26, pillH - 8));
        const cardH = Math.max(64, Math.min(160, Number(config.islandCardHeight) || 104));
        const cardFontPx = Math.max(12, Math.min(26, Number(config.islandCardFontSize) || 18));
        const artSz = Math.max(36, Math.min(76, cardH - 28));
        const scrollMaxH = Math.round(cardH * 4 + 64);
        const pillBg = paused
            ? `rgba(${r255}, ${g255}, ${b255}, ${Math.max(0.92, ta).toFixed(3)})`
            : `rgba(${r255}, ${g255}, ${b255}, ${Math.max(0.84, ta).toFixed(3)})`;
        const pillHoverBg = paused
            ? (surfaceIsDark ? 'rgba(32, 39, 54, 0.97)' : 'rgba(255, 255, 255, 0.98)')
            : (surfaceIsDark ? 'rgba(32, 39, 54, 0.94)' : 'rgba(255, 255, 255, 0.95)');
        const cardBg = paused
            ? `rgba(${r255}, ${g255}, ${b255}, ${Math.max(0.94, ta).toFixed(3)})`
            : `rgba(${r255}, ${g255}, ${b255}, ${Math.max(0.78, Math.min(0.92, ta)).toFixed(3)})`;
        const badgeBg = surfaceIsDark ? 'rgba(255, 159, 10, 0.24)' : 'rgba(255, 149, 0, 0.20)';
        const badgeBorder = surfaceIsDark ? 'rgba(255, 184, 77, 0.72)' : 'rgba(217, 119, 6, 0.55)';
        const badgeText = surfaceIsDark ? '#FFD68A' : '#9A5700';
        const shadowPill = surfaceIsDark
            ? '0 2px 8px rgba(0, 0, 0, 0.24)'
            : '0 2px 8px rgba(15, 23, 42, 0.11)';
        const shadowCard = surfaceIsDark
            ? '0 9px 22px rgba(0, 0, 0, 0.30)'
            : '0 9px 22px rgba(15, 23, 42, 0.13)';

        return `
.ls-island-btn {
    -natural-hpadding: 2px;
    -minimum-hpadding: 2px;
    padding: 0 2px;
    margin: 0;
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.ls-island-btn:hover,
.ls-island-btn:active,
.ls-island-btn:checked,
.ls-island-btn:focus {
    background-color: transparent;
    box-shadow: none;
}

.ls-island-pill {
    width: ${pillW}px;
    min-width: ${pillW}px;
    max-width: ${pillW}px;
    height: ${pillH}px;
    min-height: ${pillH}px;
    max-height: ${pillH}px;
    background-color: ${pillBg};
    border-radius: 999px;
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: ${shadowPill};
    padding: 0 11px 0 6px;
    margin: 1px 2px;
    spacing: 8px;
    transition-duration: ${durationMs}ms;
}

.ls-island-btn:hover .ls-island-pill {
    background-color: ${pillHoverBg};
    border-top-color: ${rimShimmer};
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.18);
}

.ls-island-cover-sm {
    width: ${pillCoverSz}px;
    height: ${pillCoverSz}px;
    min-width: ${pillCoverSz}px;
    min-height: ${pillCoverSz}px;
    border-radius: 999px;
    background-size: cover;
    background-color: ${chipBg};
}

.ls-island-pill-viewport {
    min-width: 0px;
}

.ls-island-pill-label {
    font-size: ${pillFontPx}px;
    font-weight: 600;
    color: ${fgPrimary};
}

.ls-island-status-dot {
    width: 6px;
    height: 6px;
    border-radius: 999px;
    margin-left: 1px;
}

.ls-island-unread-badge {
    min-width: 20px;
    height: 20px;
    min-height: 20px;
    padding: 0 5px;
    border-radius: 999px;
    background-color: ${badgeBg};
    border: 1px solid ${badgeBorder};
}

.ls-island-unread-badge-text {
    font-size: 11px;
    font-weight: 700;
    font-feature-settings: "tnum";
    color: ${badgeText};
    text-align: center;
}

.ls-island-overlay {
    width: ${overlayW}px;
    padding: 0;
    spacing: 6px;
    background-color: transparent;
}

.ls-island-scroll {
    max-height: ${scrollMaxH}px;
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.ls-island-stack {
    padding: 14px ${ISLAND_STACK_SIDE_PADDING}px 26px;
    spacing: 12px;
}

.ls-island-standard-size {
    height: ${cardH}px;
    min-height: ${cardH}px;
    max-height: ${cardH}px;
}

.ls-island-card-item {
    width: ${cardW}px;
    padding: 0;
    border-radius: 24px;
    background-color: ${cardBg};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: ${shadowCard};
    color: ${fgPrimary};
    transition-duration: ${durationMs}ms;
}

.ls-island-card-glass {
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.ls-island-card-item.ls-island-native-glass,
.ls-island-osd-card.ls-island-native-glass {
    background-color: transparent;
    border: none;
    border-top: none;
    border-left: none;
    border-right: none;
    border-bottom: none;
    box-shadow: none;
}

.ls-island-card-inner {
    padding: 12px 18px;
    spacing: 14px;
    background-color: transparent;
}

.ls-island-card-lens {
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.ls-island-card-icon-btn {
    width: ${artSz}px;
    height: ${artSz}px;
    min-width: ${artSz}px;
    min-height: ${artSz}px;
    padding: 0;
    margin: 0;
    border-radius: 14px;
    background-size: cover;
    background-color: ${chipBg};
    border: 1px solid ${rimSide};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-card-icon-btn:hover {
    border-color: ${rimShimmer};
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.24);
}

.ls-island-card-art {
    width: ${artSz}px;
    height: ${artSz}px;
    border-radius: 14px;
    background-size: cover;
}

.ls-island-card-center {
    spacing: 4px;
}
/* Managed cards use content allocation rather than the standard notification size. */
.ls-agent-card-auto .ls-island-card-inner { padding: 10px 15px; spacing: 10px; }
.ls-agent-card-auto .ls-island-card-icon-btn,
.ls-agent-card-auto .ls-island-card-art { width: 30px; min-width: 30px; height: 30px; min-height: 30px; border-radius: 9px; }
.ls-agent-card-auto .ls-island-card-icon-btn { margin-top: 1px; }
.ls-agent-card-auto .ls-island-card-tag { max-width: 106px; padding: 2px 7px; }
.ls-agent-card-auto .ls-island-card-title { max-height: ${Math.ceil(cardFontPx * 3.1)}px; }
.ls-agent-card-auto .ls-island-card-center, .ls-agent-card-content { spacing: 6px; }
.ls-agent-card-auto .ls-island-agent-rows { padding: 1px 0; }
.ls-agent-stable-percent { min-width: 44px; text-align: right; }

/* Determinate agent progress: natural height, existing glass/lens and motion policy. */
.ls-agent-progress-card-body { padding: 10px 17px 15px; spacing: 5px; }
.ls-agent-progress-line { spacing: 9px; }
.ls-agent-progress-heading { font-size: ${cardFontPx}px; font-weight: 700; color: ${fgPrimary}; }
.ls-agent-progress-stage, .ls-agent-progress-note { font-size: ${Math.max(12,cardFontPx - 3)}px; color: ${fgMuted}; }
.ls-agent-progress-percent { font-size: ${cardFontPx}px; font-weight: 700; color: ${fgPrimary}; font-feature-settings: "tnum"; }
.ls-agent-progress-close { padding: 0; width: 30px; height: 30px; border-radius: 15px; color: ${fgMuted}; background-color: transparent; }
.ls-agent-progress-close:hover, .ls-agent-progress-close:focus { color: ${fgPrimary}; background-color: ${chipHoverBg}; }
.ls-agent-progress-close:focus { box-shadow: inset 0 0 0 2px ${fgPrimary}; }
.ls-agent-card-track, .ls-agent-pill-track { background-color: ${trackBg}; border-radius: 4px; }
.ls-agent-card-track { height: 5px; }
.ls-agent-track-fill { background-color: ${surfaceIsDark ? '#72dbea' : '#147386'}; border-radius: 4px; }
.ls-agent-pill-meter { spacing: 1px; min-width: 30px; }
.ls-agent-pill-percent { font-size: ${Math.max(10, Math.min(pillFontPx-1,pillH-12))}px; font-weight: 700; color: ${fgPrimary}; font-feature-settings: "tnum"; }
.ls-agent-pill-track { height: 2px; }

.ls-island-agent-rows { spacing: 6px; padding: 4px 0; }
.ls-island-agent-metric { spacing: 10px; }
.ls-island-agent-value { font-size: 15px; font-weight: 700; color: ${fgPrimary}; }
.ls-island-agent-progress { height: 5px; border-radius: 3px; background-color: rgba(150,180,210,0.22); }
.ls-island-agent-fill { border-radius: 3px; background-color: #57D7E8; }

.ls-island-card-body-btn {
    padding: 0;
    margin: 0;
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.ls-island-card-body-btn:hover .ls-island-card-title {
    color: ${fgPrimary};
}

.ls-island-card-top {
    spacing: 8px;
}

.ls-island-card-title {
    font-size: ${cardFontPx + 1}px;
    font-weight: 700;
    color: ${fgPrimary};
}

.ls-island-card-tag {
    font-size: ${Math.max(12, cardFontPx - 4)}px;
    font-weight: 600;
    padding: 2px 9px;
    border-radius: 999px;
    background-color: ${chipBg};
    color: ${fgPrimary};
}

.ls-island-card-mid {
    spacing: 8px;
}

.ls-island-card-sub {
    font-size: ${Math.max(13, cardFontPx - 2)}px;
    color: ${fgMuted};
}

.ls-island-card-time {
    font-size: ${Math.max(12, cardFontPx - 4)}px;
    font-feature-settings: "tnum";
    color: ${fgMuted};
}

.ls-island-mini-progress-hit {
    height: 14px;
}

.ls-island-mini-progress-bg {
    height: 4px;
    border-radius: 999px;
    background-color: ${trackBg};
}

.ls-island-mini-progress-fg {
    height: 4px;
    border-radius: 999px;
}

.ls-island-mini-progress-knob {
    width: 10px;
    height: 10px;
    border-radius: 999px;
    background-color: #FFFFFF;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
}

.ls-island-card-right {
    spacing: 7px;
}

.ls-island-mini-ctrl {
    width: 32px;
    height: 32px;
    border-radius: 999px;
    padding: 0;
    background-color: ${chipBg};
    color: ${fgPrimary};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-mini-ctrl:focus, .ls-island-card-icon-btn:focus,
.ls-island-mini-play:focus, .ls-island-mini-action:focus, .ls-agent-option:focus {
    box-shadow: inset 0 0 0 2px ${fgPrimary};
}
.ls-island-mini-ctrl:hover {
    background-color: ${chipHoverBg};
    box-shadow: inset 0 1px 0 0 rgba(255, 255, 255, ${(0.18 + spec * 0.22).toFixed(3)});
}

.ls-island-mini-play {
    width: 38px;
    height: 38px;
    border-radius: 999px;
    padding: 0;
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-mini-play:hover {
    opacity: 0.90;
}

.ls-island-mini-action { height: 36px; padding: 0 10px; }
.ls-island-inline-actions { spacing: 4px; }
.ls-file-compact .ls-island-card-inner { padding: 10px 10px; spacing: 8px; }
.ls-file-compact .ls-island-card-icon-btn, .ls-file-compact .ls-island-card-art {
    width: 36px; height: 36px; min-width: 36px; min-height: 36px;
}
.ls-file-compact .ls-island-mini-action { padding: 0 7px; font-size: ${Math.min(15, Math.max(13, cardFontPx - 3))}px; }
.ls-agent-option { min-height: 34px; padding: 5px 9px; }

.ls-island-mini-action, .ls-agent-option {
    border-radius: 999px;
    font-size: ${Math.max(13, cardFontPx - 3)}px;
    font-weight: 600;
    background-color: ${chipBg};
    color: ${fgPrimary};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-mini-action:focus,
.ls-island-mini-action:hover,
.ls-agent-option:focus,
.ls-agent-option:hover {
    background-color: ${chipHoverBg};
}

/* Compact native transfer cards. Keep progress separate from the ellipsized filename. */
.ls-island-card-item.ls-transfer {
    min-height: 82px; border-radius: 21px;
}
.ls-transfer .ls-island-card-inner { padding: 8px 14px; spacing: 11px; }
.ls-transfer .ls-island-card-center { spacing: 1px; }
.ls-transfer .ls-island-card-icon-btn {
    width: 44px; min-width: 44px; height: 44px; min-height: 44px;
    border-radius: 14px; border: 1px solid rgba(79,216,207,0.24);
    background-color: rgba(79,216,207,0.14); color: ${surfaceIsDark ? '#75EADD' : '#00675D'};
}
.ls-transfer .ls-transfer-done {
    background-color: rgba(65,205,143,0.16); color: ${surfaceIsDark ? '#73EDB4' : '#09613E'};
}
.ls-transfer .ls-transfer-warning {
    background-color: rgba(245,172,80,0.16); color: ${surfaceIsDark ? '#FFD18C' : '#894609'};
}
.ls-transfer .ls-island-card-title { font-size: ${Math.min(20,cardFontPx)}px; }
.ls-transfer .ls-island-card-sub { font-size: ${Math.max(13, Math.min(17,cardFontPx-3))}px; }
.ls-transfer .ls-island-card-tag { font-size: 12px; padding: 2px 7px; }
.ls-transfer-meter { spacing: 8px; }
.ls-transfer-percent {
    min-width: 42px; font-size: 13px; font-weight: 700; text-align: right;
    font-feature-settings: "tnum"; color: ${surfaceIsDark ? '#80E8DB' : '#00665C'};
}
.ls-transfer .ls-island-mini-action { height: 34px; padding: 0 13px; font-size: 14px; }
.ls-transfer .ls-island-mini-action:focus { box-shadow: inset 0 0 0 2px ${fgPrimary}; }
.ls-transfer .ls-island-mini-action.ls-transfer-accept {
    background-color: #55DFCA; color: #082F2B; font-weight: 700; padding: 0 19px;
    box-shadow: 0 2px 7px rgba(22,187,164,0.25);
}
.ls-transfer .ls-island-mini-action.ls-transfer-accept:hover { background-color: #81F1DD; }
.ls-transfer .ls-island-mini-action.ls-transfer-accept:active { background-color: #3BC6B3; }
.ls-transfer .ls-island-mini-action.ls-transfer-accept:focus { box-shadow: inset 0 0 0 2px #105951; }
.ls-transfer-narrow .ls-island-card-inner { padding: 8px 9px; spacing: 7px; }
.ls-transfer-narrow .ls-island-card-icon-btn { width: 34px; min-width: 34px; height: 34px; min-height: 34px; border-radius: 11px; }
.ls-transfer-narrow .ls-island-card-title { font-size: 14px; }
.ls-transfer-narrow .ls-island-card-tag { font-size: 11px; padding: 1px 4px; }
.ls-transfer-narrow .ls-island-card-sub { font-size: 13px; }
.ls-transfer-narrow .ls-island-mini-action { padding: 0 7px; font-size: 13px; }
.ls-transfer-narrow .ls-island-mini-action.ls-transfer-accept { padding: 0 12px; }

.ls-island-choice {
    border-radius: 12px;
    background-color: rgba(94, 151, 235, 0.16);
    border: 1px solid rgba(128, 182, 245, 0.28);
}
.ls-island-choice:hover, .ls-island-choice:focus {
    background-color: rgba(94, 151, 235, 0.34);
    border-color: rgba(128, 182, 245, 0.80);
}

.ls-island-mini-close {
    width: 34px;
    height: 34px;
    padding: 0;
    border-radius: 999px;
    background-color: ${chipBg};
    color: ${fgMuted};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-mini-close:hover {
    background-color: rgba(255, 69, 58, 0.30);
    color: ${fgPrimary};
}

.ls-island-otp-btn {
    height: 34px;
    padding: 0 14px;
    border-radius: 999px;
    font-size: ${Math.max(13, cardFontPx - 3)}px;
    font-weight: 700;
    background-color: rgba(87, 215, 232, 0.24);
    border: 1px solid rgba(87, 215, 232, 0.45);
    color: ${fgPrimary};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-otp-btn:hover {
    background-color: rgba(87, 215, 232, 0.38);
}

.ls-island-mini-snooze {
    width: 34px;
    height: 34px;
    padding: 0;
    border-radius: 999px;
    background-color: ${chipBg};
    color: ${fgMuted};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-mini-snooze:hover {
    background-color: ${chipHoverBg};
    color: ${fgPrimary};
}

.ls-island-privacy-dot {
    width: 7px;
    height: 7px;
    border-radius: 999px;
    margin-right: 1px;
}

.ls-island-osd-card {
    min-width: 320px;
    padding: 0;
    border-radius: 999px;
    background-color: ${cardBg};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: ${shadowCard};
    color: ${fgPrimary};
}

.ls-island-osd-inner {
    padding: 10px 18px;
    spacing: 12px;
    background-color: transparent;
}

.ls-island-osd-label {
    font-size: ${Math.max(14, cardFontPx - 1)}px;
    font-weight: 600;
    color: ${fgPrimary};
}

.ls-island-osd-val {
    font-size: ${Math.max(13, cardFontPx - 2)}px;
    font-feature-settings: "tnum";
    color: ${fgMuted};
}

.ls-island-osd-bar-bg {
    height: 5px;
    border-radius: 999px;
    background-color: ${trackBg};
}

.ls-island-osd-bar-fg {
    height: 5px;
    border-radius: 999px;
    background-color: #57D7E8;
}

.ls-island-reply-row,
.ls-island-tools-strip,
.ls-island-tool-panel {
    margin: 0 16px;
    padding: 7px 10px;
    spacing: 6px;
    border-radius: 16px;
    background-color: ${cardBg};
    border: 1px solid ${rimSide};
    box-shadow: ${shadowCard};
    color: ${fgPrimary};
}

.ls-island-solar-edge { font-size: 10px; font-weight: 500; spacing: 3px; }
.ls-island-weather-glass-layer { margin: 0 16px; border-radius: 16px; background-color: transparent; }
.ls-island-tool-panel.ls-island-weather-native { background-color: transparent; border-color: transparent; box-shadow: none; }
.ls-weather-current-box { spacing: 14px; padding: 7px 0; }
.ls-weather-main { spacing: 10px; }
.ls-weather-current-temp { font-size: 38px; font-weight: 700; }
.ls-weather-current-temp.compact { font-size: 32px; }
.ls-weather-condition { font-size: 14px; font-weight: 600; }
.ls-weather-overview { spacing: 10px; padding: 3px 0; }
.ls-weather-metrics { spacing: 6px; }
.ls-weather-metric-group { spacing: 6px; }
.ls-weather-metric { background-color: ${chipBg}; border-radius: 9px; padding: 5px 7px; spacing: 5px; }
.ls-weather-metric-label { color: ${fgMuted}; font-size: 12px; }
.ls-weather-metric-value { color: ${fgPrimary}; font-size: 14px; font-weight: 600; }
.ls-weather-plot { background-color: ${chipBg}; border-radius: 9px; color: ${fgPrimary}; }
.ls-weather-chart-legend { spacing: 4px; padding: 0 3px; }
.ls-weather-chart-legend StLabel { font-size: 12px; }
.ls-weather-axis-temp, .ls-weather-axis-rain { font-weight: 700; color: ${fgPrimary}; }
.ls-weather-chart-time { color: ${fgMuted}; }

.ls-weather-view-switch { spacing: 6px; padding: 1px 0; }
.ls-weather-short { spacing: 3px; padding-top: 4px; padding-bottom: 4px; }
.ls-weather-short .ls-weather-overview { padding: 1px 0; }
.ls-weather-short .ls-island-weather-column { padding: 3px 4px; spacing: 2px; }
.ls-weather-short .ls-island-weather-forecast { padding: 1px 0; }
.ls-weather-short .ls-weather-current-box { padding: 4px 0; spacing: 6px; }
.ls-weather-short .ls-weather-metric { padding: 3px 5px; }
.ls-weather-short .ls-weather-metric-group { spacing: 3px; }

.ls-island-weather-temp { font-size: 25px; font-weight: 700; }
.ls-island-weather-forecast { spacing: 5px; padding: 4px 0; }
.ls-island-weather-column { min-width: 66px; padding: 7px 5px; spacing: 5px; border-radius: 12px; background-color: rgba(126,160,197,0.11); }
.ls-island-weather-value { font-size: 15px; font-weight: 700; }
.ls-island-reply-entry,
.ls-island-tool-entry {
    padding: 5px 10px;
    border-radius: 10px;
    background-color: ${chipBg};
    border: 1px solid ${rimSide};
    color: ${fgPrimary};
    font-size: 0.86em;
}

.ls-island-reply-send {
    height: 26px;
    padding: 0 10px;
    border-radius: 999px;
    font-size: 0.78em;
    font-weight: 600;
    background-color: rgba(87, 215, 232, 0.28);
    color: ${fgPrimary};
}

.ls-island-tools-strip {
    padding: 5px 8px;
    border-radius: 999px;
    spacing: 4px;
}

.ls-island-tool-icon-btn {
    width: 28px;
    height: 28px;
    padding: 0;
    border-radius: 999px;
    background-color: transparent;
    color: ${fgMuted};
    transition-duration: ${Math.min(120,durationMs)}ms;
}

.ls-island-tool-icon-btn:focus,
.ls-island-tool-icon-btn:hover,
.ls-island-tool-icon-btn-active {
    background-color: ${chipHoverBg};
    color: ${fgPrimary};
}

.ls-island-tool-icon-btn-active {
    color: #a3d9ff;
    background-color: rgba(62, 145, 238, 0.23);
}

.ls-island-tool-icon-btn:active, .ls-island-mini-action:active, .ls-agent-option:active {
    background-color: rgba(70, 148, 238, 0.34);
}

.ls-island-tool-header {
    spacing: 6px;
}

.ls-island-tool-title {
    font-size: 0.88em;
    font-weight: 700;
    color: ${fgPrimary};
}

.ls-island-tool-sub {
    font-size: 0.78em;
    color: ${fgMuted};
}

.ls-island-tool-row {
    spacing: 8px;
    padding: 3px 2px;
}

.ls-island-tool-pill {
    height: 24px;
    padding: 0 9px;
    border-radius: 999px;
    font-size: 0.76em;
    font-weight: 600;
    background-color: ${chipBg};
    color: ${fgPrimary};
}

.ls-island-tool-pill:hover {
    background-color: ${chipHoverBg};
}

.ls-island-tool-pill-active {
    background-color: rgba(87, 215, 232, 0.28);
    border: 1px solid rgba(87, 215, 232, 0.55);
}

.ls-island-tool-slider-hit {
    height: 14px;
}

.ls-island-sysmon-grid {
    spacing: 6px;
}

.ls-island-sysmon-cell {
    padding: 6px 8px;
    border-radius: 10px;
    background-color: ${chipBg};
}

.ls-island-drop-item {
    padding: 4px 8px;
    border-radius: 10px;
    background-color: ${chipBg};
    spacing: 6px;
}

.ls-island-pin-win {
    padding: 6px;
    border-radius: 16px;
    background-color: ${cardBg};
    border: 1px solid ${rimHighlight};
    box-shadow: ${shadowCard};
}

.ls-island-pin-close {
    width: 24px;
    height: 24px;
    border-radius: 999px;
    background-color: rgba(20, 24, 34, 0.72);
    color: #FFFFFF;
}

.ls-island-pin-close:hover {
    background-color: rgba(255, 69, 58, 0.85);
}

.ls-island-stack-footer {
    padding: 0 16px 10px 16px;
    spacing: 6px;
}

.ls-island-clear-all-btn {
    height: 26px;
    padding: 0 12px;
    border-radius: 999px;
    font-size: 0.76em;
    font-weight: 600;
    background-color: ${cardBg};
    border: 1px solid ${rimSide};
    color: ${fgPrimary};
    transition-duration: ${Math.min(140,durationMs)}ms;
}

.ls-island-clear-all-btn:hover {
    background-color: rgba(255, 69, 58, 0.28);
    border-color: rgba(255, 69, 58, 0.45);
}
`;
    }

    _buildCss(config, effectiveMode) {
        const dark = this._isDarkMode();
        const activeTintStr = (config.adaptiveThemeTint && dark)
            ? config.darkModeTintColor
            : config.tintColor;
        const [tr, tg, tb, ta] = parseRgbaColor(
            activeTintStr,
            dark ? [22 / 255, 27 / 255, 39 / 255, 0.78] : [245 / 255, 248 / 255, 254 / 255, 0.74]
        );
        const r255 = Math.round(tr * 255);
        const g255 = Math.round(tg * 255);
        const b255 = Math.round(tb * 255);
        const luma = 0.2126 * tr + 0.7152 * tg + 0.0722 * tb;
        const surfaceIsDark = config.adaptiveThemeTint ? dark : luma < 0.52;

        const textFallback = surfaceIsDark
            ? [243 / 255, 246 / 255, 252 / 255, 0.96]
            : [20 / 255, 26 / 255, 38 / 255, 0.96];
        const activeTextStr = surfaceIsDark
            ? (config.darkModeTextColor || 'rgba(243,246,252,0.96)')
            : (config.lightModeTextColor || 'rgba(20,26,38,0.96)');
        const [fr, fg, fb, fa] = parseRgbaColor(activeTextStr, textFallback);
        const fr255 = Math.round(fr * 255);
        const fg255 = Math.round(fg * 255);
        const fb255 = Math.round(fb * 255);
        const fgPrimary = `rgba(${fr255}, ${fg255}, ${fb255}, ${Math.max(0.86, fa).toFixed(3)})`;
        const fgMuted = `rgba(${fr255}, ${fg255}, ${fb255}, 0.76)`;
        const chipBg = surfaceIsDark ? 'rgba(255, 255, 255, 0.14)' : 'rgba(15, 23, 42, 0.09)';
        const chipHoverBg = surfaceIsDark ? 'rgba(255, 255, 255, 0.24)' : 'rgba(15, 23, 42, 0.16)';
        const trackBg = surfaceIsDark ? 'rgba(255, 255, 255, 0.16)' : 'rgba(15, 23, 42, 0.14)';
        const sepColor = surfaceIsDark ? 'rgba(255, 255, 255, 0.14)' : 'rgba(15, 23, 42, 0.12)';
        const menuHoverBg = surfaceIsDark ? 'rgba(255, 255, 255, 0.14)' : 'rgba(15, 23, 42, 0.09)';
        const menuPressBg = surfaceIsDark ? 'rgba(255, 255, 255, 0.22)' : 'rgba(15, 23, 42, 0.15)';

        const [ptr, ptg, ptb] = parseRgbaColor(config.topBarTintColor, [0.09, 0.11, 0.14, 0.24]);
        const pr255 = Math.round(ptr * 255);
        const pg255 = Math.round(ptg * 255);
        const pb255 = Math.round(ptb * 255);
        const panelAlpha = Math.max(0.0, Math.min(0.85, Number(config.topBarOpacity) ?? 0.38));
        const panelLuma = 0.2126 * ptr + 0.7152 * ptg + 0.0722 * ptb;
        const panelFg = panelLuma < 0.54 ? '#F4F7FD' : '#141A26';

        const shimmer = resolveShimmerColors(config);
        const sr = Math.round(shimmer.primary[0] * 255);
        const sg = Math.round(shimmer.primary[1] * 255);
        const sb = Math.round(shimmer.primary[2] * 255);
        const shimBorderAlpha = Math.min(0.85, 0.24 + shimmer.intensity * 0.45);

        const radius = Math.max(6, Number(config.cornerRadius) || 22);
        const spec = Math.max(0.06, Number(config.specularStrength) || 0.26);
        const borderStrength = Math.max(0.1, Number(config.edgeBorder) || 0.45);
        const tintStrength = Math.max(0.0, Math.min(1.0, Number(config.tintStrength) ?? 0.24));
        const tintAlpha = Math.max(0.08, Math.min(0.86, tintStrength * 0.85 + ta * 0.45));
        const popoverAlpha = Math.max(ta, Math.min(0.90, 0.60 + tintStrength * 0.40));
        const durationMs = config.reduceMotion ? 0 : Math.max(80, Number(config.springDurationMs) || 190);

        const rimHighlight = surfaceIsDark
            ? `rgba(255, 255, 255, ${(0.22 + spec * 0.50).toFixed(3)})`
            : `rgba(255, 255, 255, ${(0.55 + spec * 0.35).toFixed(3)})`;
        const shimmerEnabled = config.shimmerStyle !== 'none' && shimmer.intensity > 0.001;
        const rimShimmer = shimmerEnabled
            ? `rgba(${sr}, ${sg}, ${sb}, ${shimBorderAlpha.toFixed(3)})`
            : rimHighlight;
        const rimSide = surfaceIsDark
            ? `rgba(255, 255, 255, ${(0.12 + borderStrength * 0.25).toFixed(3)})`
            : `rgba(18, 26, 40, ${(0.10 + borderStrength * 0.16).toFixed(3)})`;
        const rimBottom = surfaceIsDark
            ? `rgba(255, 255, 255, ${(0.08 + spec * 0.22).toFixed(3)})`
            : `rgba(18, 22, 28, ${(0.10 + borderStrength * 0.16).toFixed(3)})`;
        const surfaceTint = `rgba(${r255}, ${g255}, ${b255}, ${tintAlpha.toFixed(3)})`;
        const popoverSurface = `rgba(${r255}, ${g255}, ${b255}, ${popoverAlpha.toFixed(3)})`;
        const cardSurface = `rgba(${r255}, ${g255}, ${b255}, ${Math.max(0.68, Math.min(0.90, ta * 0.72 + tintStrength * 0.42)).toFixed(3)})`;
        const cardHover = surfaceIsDark
            ? `rgba(255, 255, 255, ${(0.14 + spec * 0.28).toFixed(3)})`
            : `rgba(255, 255, 255, ${(0.72 + spec * 0.22).toFixed(3)})`;

        const islandCss = this._buildIslandCss(config, effectiveMode, {
            dark, surfaceIsDark, rimHighlight, rimSide, rimBottom, rimShimmer,
            cardSurface, spec, durationMs, fgPrimary, fgMuted,
            chipBg, chipHoverBg, trackBg, r255, g255, b255, ta,
        });

        if (effectiveMode === 'paused')
            return `/* Liquid Shell paused */\n${islandCss}\n`;

        const dockBgRule = config.dockPreserveTint
            ? ''
            : `background-color: ${surfaceTint};`;

        return `
/* Generated by Liquid Shell v2.0 (${effectiveMode}) */
${islandCss}
.lgs-dock-surface {
    ${dockBgRule}
    border-radius: ${Math.max(24, radius + 8)}px;
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 2px 3px 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
}

.lgs-dock-surface.lgs-hovered {
    border-top-color: ${rimShimmer};
    border-left-color: ${rimShimmer};
    box-shadow: inset 0 2px 3px 0 ${rimShimmer};
}

.lgs-dock-icon {
    border-radius: ${Math.max(10, radius - 4)}px;
    transition-duration: ${durationMs}ms;
}

.lgs-dock-icon:hover,
.lgs-dock-icon.lgs-hovered {
    background-color: rgba(255, 255, 255, ${(0.12 + spec * 0.24).toFixed(3)});
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-dock-icon.lgs-pressed {
    background-color: rgba(255, 255, 255, ${(0.20 + spec * 0.30).toFixed(3)});
    box-shadow: inset 0 0 0 1px ${rimShimmer};
}

.lgs-glass-preview {
    border-radius: ${radius}px;
    background-color: ${cardSurface};
    color: ${fgPrimary};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
}

.lgs-glass-preview StLabel,
.lgs-glass-preview StIcon {
    color: ${fgPrimary};
}

.lgs-glass-preview-card {
    border-radius: ${Math.max(10, radius - 6)}px;
    border: 1px solid ${rimSide};
    color: ${fgPrimary};
    transition-duration: ${durationMs}ms;
}

.lgs-glass-preview-card.lgs-hovered {
    background-color: ${cardHover};
    border-color: ${rimShimmer};
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-glass-notification {
    border-radius: ${radius}px;
    background-color: ${cardSurface};
    color: ${fgPrimary};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
}

.lgs-glass-notification StLabel,
.lgs-glass-notification StIcon {
    color: ${fgPrimary};
}

.lgs-glass-notification.lgs-hovered {
    border-top-color: ${rimShimmer};
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-glass-popover {
    border-radius: ${Math.min(34, radius + 4)}px;
    background-color: ${popoverSurface};
    color: ${fgPrimary};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
}

/* Compound selectors beat BMS's important border/shadow/color overrides. */
.lgs-glass-popover.bms-popup-liquid-glass,
.lgs-glass-notification.bms-popup-liquid-glass,
.lgs-glass-preview.bms-popup-liquid-glass {
    border-top: 1px solid ${rimHighlight} !important;
    border-left: 1px solid ${rimSide} !important;
    border-right: 1px solid ${rimSide} !important;
    border-bottom: 1px solid ${rimBottom} !important;
    box-shadow: inset 0 1px 0 0 ${rimHighlight} !important;
}

.lgs-glass-popover.bms-popup-liquid-glass,
.lgs-glass-popover.bms-popup-liquid-glass .popup-menu-content,
.lgs-glass-popover .popup-menu-content,
.lgs-glass-popover .popup-sub-menu,
.lgs-glass-popover .quick-settings,
.lgs-glass-popover .quick-toggle-menu,
.lgs-glass-popover .message-list,
.lgs-glass-popover .calendar {
    background-color: ${popoverSurface} !important;
    color: ${fgPrimary} !important;
}

.lgs-glass-popover .popup-menu-item,
.lgs-glass-popover .popup-menu-item StLabel,
.lgs-glass-popover .popup-menu-item StIcon,
.lgs-glass-popover StLabel,
.lgs-glass-popover StIcon {
    color: ${fgPrimary} !important;
}

.lgs-glass-popover .popup-menu-item:insensitive,
.lgs-glass-popover .popup-menu-item:insensitive StLabel,
.lgs-glass-popover .popup-inactive-menu-item,
.lgs-glass-popover .popup-inactive-menu-item StLabel,
.lgs-glass-popover .dim-label {
    color: ${fgMuted} !important;
}

.lgs-glass-popover .popup-separator-menu-item .popup-separator-menu-item-separator {
    background-color: ${sepColor} !important;
}

.lgs-menu-item {
    border-radius: 99px;
    color: ${fgPrimary} !important;
    transition-duration: ${durationMs}ms;
}

.lgs-menu-item StLabel,
.lgs-menu-item StIcon {
    color: ${fgPrimary} !important;
}

.lgs-menu-item:hover,
.lgs-menu-item.lgs-hovered {
    background-color: ${menuHoverBg} !important;
    color: ${fgPrimary} !important;
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-menu-item:active,
.lgs-menu-item.lgs-pressed {
    background-color: ${menuPressBg} !important;
    color: ${fgPrimary} !important;
    box-shadow: inset 0 0 0 1px ${rimShimmer};
}

.lgs-glass-search,
.lgs-glass-folder {
    background-color: ${surfaceTint};
    color: ${fgPrimary};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
}

.lgs-glass-search StLabel,
.lgs-glass-search StIcon,
.lgs-glass-folder StLabel,
.lgs-glass-folder StIcon {
    color: ${fgPrimary};
}

.lgs-glass-search {
    border-radius: 99px;
}

.lgs-glass-folder {
    border-radius: ${Math.max(20, radius + 6)}px;
}

.lgs-glass-search.lgs-hovered,
.lgs-glass-folder.lgs-hovered {
    border-top-color: ${rimShimmer};
    border-left-color: ${rimShimmer};
    box-shadow: inset 0 1px 2px 0 ${rimShimmer};
}

/* Top Bar: Borderless phone-style or soft static glass + localized hover pills */
.lgs-panel-borderless {
    margin: 0 !important;
    border-radius: 0 !important;
    background-color: transparent !important;
    background-gradient-direction: none !important;
    border: none !important;
    border-top: none !important;
    border-bottom: none !important;
    border-left: none !important;
    border-right: none !important;
    box-shadow: none !important;
    color: #F4F7FD;
    transition-duration: ${durationMs}ms;
}

.lgs-panel-borderless .panel-button {
    color: #F4F7FD;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
    icon-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
}

.lgs-panel-static {
    margin: 0;
    border-radius: 0;
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${panelAlpha.toFixed(3)});
    color: ${panelFg};
    border: none;
    box-shadow: none;
    transition-duration: ${durationMs}ms;
}

.lgs-panel-static.lgs-panel-static-solid {
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${Math.min(0.88, panelAlpha + 0.18).toFixed(3)});
}

.lgs-panel-floating {
    margin: 4px 10px 0 10px;
    border-radius: 16px;
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${panelAlpha.toFixed(3)});
    color: ${panelFg};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
}

.lgs-panel-static .panel-button,
.lgs-panel-floating .panel-button {
    color: ${panelFg};
}

.lgs-panel-button {
    border-radius: 99px;
    transition-duration: ${durationMs}ms;
}

.lgs-panel-button.lgs-hovered {
    background-color: ${surfaceIsDark ? 'rgba(255, 255, 255, 0.18)' : 'rgba(255, 255, 255, 0.28)'};
    border: 1px solid ${rimHighlight};
    box-shadow: inset 0 1px 0 0 ${rimHighlight}, 0 2px 8px rgba(0, 0, 0, 0.18);
}

.lgs-panel-button.lgs-pressed {
    background-color: ${surfaceIsDark ? 'rgba(255, 255, 255, 0.26)' : 'rgba(255, 255, 255, 0.38)'};
    border: 1px solid ${rimShimmer};
    box-shadow: inset 0 0 0 1px ${rimShimmer};
}

.lgs-focus-ring {
    border-radius: 12px;
    border: 2px solid ${rimShimmer};
    background-color: transparent;
}
`;
    }

    apply(config, effectiveMode) {
        this._lastConfig = config;
        this._lastEffectiveMode = effectiveMode;
        const theme = this._themeContext?.get_theme() ?? St.ThemeContext.get_for_stage(global.stage).get_theme();

        this._applying = true;
        try {
            if (effectiveMode === 'paused' && config.islandEnabled === false) {
                this._unload(this._loadedTheme ?? theme);
                return;
            }

            const css = this._buildCss(config, effectiveMode);
            // Non-visual preference changes must not invalidate every themed actor.
            if (this._loadedFile && this._loadedTheme === theme && this._loadedCss === css)
                return;
            this._unload(this._loadedTheme ?? theme);
            GLib.mkdir_with_parents(this._cacheDir, 0o755);
            GLib.file_set_contents(this._cssPath, css);

            const file = Gio.File.new_for_path(this._cssPath);
            try {
                theme.load_stylesheet(file);
                this._loadedCss = css;
                this._loadedFile = file;
                this._loadedTheme = theme;
            } catch (_err) {
                this._loadedFile = null;
                this._loadedTheme = null;
            }
        } finally {
            this._applying = false;
        }
    }

    _unload(theme) {
        this._loadedCss = null;
        if (!this._loadedFile) {
            this._loadedTheme = null;
            return;
        }
        try {
            theme?.unload_stylesheet(this._loadedFile);
        } catch (_e) {
            // Ignore already unloaded stylesheet
        }
        this._loadedFile = null;
        this._loadedTheme = null;
    }

    destroy() {
        if (this._themeChangedId && this._themeContext) {
            try {
                this._themeContext.disconnect(this._themeChangedId);
            } catch (_e) {
                // ignore
            }
            this._themeChangedId = 0;
        }
        if (this._schemeChangedId && this._interfaceSettings) {
            try {
                this._interfaceSettings.disconnect(this._schemeChangedId);
            } catch (_e) {
                // ignore
            }
            this._schemeChangedId = 0;
        }
        const theme = this._loadedTheme ?? this._themeContext?.get_theme() ?? St.ThemeContext.get_for_stage(global.stage).get_theme();
        this._unload(theme);
        this._themeContext = null;
        this._lastConfig = null;
        this._interfaceSettings = null;
    }
}
