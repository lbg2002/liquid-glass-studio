import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { parseRgbaColor, resolveShimmerColors } from '../shared/presets.js';

export class DynamicStyle {
    constructor() {
        this._cacheDir = GLib.build_filenamev([GLib.get_user_cache_dir(), 'liquid-glass-studio']);
        this._cssPath = GLib.build_filenamev([this._cacheDir, 'dynamic.css']);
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
            dark, rimHighlight, rimSide, rimBottom, rimShimmer,
            cardSurface, spec, durationMs,
        } = tokens;
        const paused = effectiveMode === 'paused';
        const monitorW = Math.max(480, Math.round(Main.layoutManager?.primaryMonitor?.width || global.stage?.get_width?.() || 1920));
        const pillW = Math.max(160, Math.min(480, Number(config.islandCompactMaxWidth) || 280));
        const pillH = Math.max(22, Math.min(40, Number(config.islandPillHeight) || 30));
        const pillFontPx = Math.max(11, Math.min(20, Number(config.islandPillFontSize) || 15));
        const pillCoverSz = Math.max(16, Math.min(26, pillH - 8));
        const rawCardW = Math.max(360, Math.min(820, Number(config.islandCardWidth) || 640));
        const cardOuterW = Math.max(300, Math.min(rawCardW, monitorW - 56));
        const cardContentW = Math.max(266, cardOuterW - 2);
        const cardH = Math.max(64, Math.min(160, Number(config.islandCardHeight) || 104));
        const cardFontPx = Math.max(12, Math.min(26, Number(config.islandCardFontSize) || 18));
        const overlayW = cardOuterW + 44;
        const artSz = Math.max(36, Math.min(76, cardH - 28));
        const scrollMaxH = Math.round(cardH * 4 + 64);
        const pillBg = paused
            ? (dark ? 'rgba(18, 22, 32, 0.94)' : 'rgba(246, 249, 255, 0.96)')
            : (dark ? 'rgba(18, 23, 33, 0.84)' : 'rgba(248, 251, 255, 0.88)');
        const pillHoverBg = paused
            ? (dark ? 'rgba(28, 34, 46, 0.97)' : 'rgba(255, 255, 255, 0.98)')
            : (dark ? 'rgba(28, 34, 48, 0.92)' : 'rgba(255, 255, 255, 0.94)');
        const cardBg = paused
            ? (dark ? 'rgba(20, 25, 36, 0.96)' : 'rgba(250, 252, 255, 0.97)')
            : (dark ? 'rgba(20, 26, 38, 0.78)' : 'rgba(244, 248, 255, 0.80)');
        const fgPrimary = dark ? '#F7F9FC' : '#141923';
        const fgMuted = dark ? 'rgba(232, 238, 248, 0.82)' : 'rgba(26, 34, 48, 0.78)';
        const chipBg = dark ? 'rgba(255, 255, 255, 0.14)' : 'rgba(18, 24, 36, 0.10)';
        const chipHoverBg = dark ? 'rgba(255, 255, 255, 0.24)' : 'rgba(18, 24, 36, 0.18)';
        const trackBg = dark ? 'rgba(255, 255, 255, 0.16)' : 'rgba(18, 24, 36, 0.14)';
        const badgeBg = dark ? 'rgba(255, 159, 10, 0.24)' : 'rgba(255, 149, 0, 0.20)';
        const badgeBorder = dark ? 'rgba(255, 184, 77, 0.72)' : 'rgba(217, 119, 6, 0.55)';
        const badgeText = dark ? '#FFD68A' : '#9A5700';
        const shadowPill = dark
            ? '0 4px 14px rgba(0, 0, 0, 0.30)'
            : '0 4px 14px rgba(15, 23, 42, 0.14)';
        const shadowCard = dark
            ? '0 8px 20px rgba(0, 0, 0, 0.38)'
            : '0 8px 20px rgba(15, 23, 42, 0.16)';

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
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.28);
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
    min-width: ${overlayW}px;
    max-width: ${overlayW}px;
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
    padding: 14px 22px 26px 22px;
    spacing: 12px;
}

.ls-island-card-item {
    width: ${cardContentW}px;
    min-width: ${cardContentW}px;
    max-width: ${cardContentW}px;
    height: ${cardH}px;
    min-height: ${cardH}px;
    max-height: ${cardH}px;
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
    transition-duration: 140ms;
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
.ls-island-rich-card .ls-island-card-inner {
    padding: 12px 16px;
    spacing: 0;
}
.ls-island-rich-card .ls-island-card-center { spacing: 6px; }
.ls-island-rich-card .ls-island-card-top { spacing: 8px; }
.ls-island-rich-card .ls-island-card-title {
    font-size: ${Math.max(14,cardFontPx)}px;
    font-weight: 600;
}
.ls-island-rich-card .ls-island-card-tag {
    font-size: ${Math.max(11,cardFontPx-5)}px;
    font-weight: 500;
    max-width: 108px;
    padding: 2px 7px;
    background-color: transparent;
    color: ${fgMuted};
}
.ls-island-agent-header-icon { color: ${fgMuted}; }
.ls-island-agent-header-close {
    margin: 12px 16px 0 0;
    width: 26px;
    height: 26px;
    padding: 0;
    border-radius: 999px;
    background-color: transparent;
    color: ${fgMuted};
}
.ls-island-agent-header-close:hover,
.ls-island-agent-header-close:focus {
    background-color: ${chipHoverBg};
    color: ${fgPrimary};
}
.ls-island-agent-actions { spacing: 6px; padding: 3px 0 0 0; }
.ls-island-agent-option {
    min-height: ${Math.max(36,cardFontPx+16)}px;
    padding: 0 12px;
    border-radius: 10px;
    background-color: ${chipBg};
    border: 1px solid ${rimSide};
    color: ${fgPrimary};
    font-size: ${Math.max(13,cardFontPx-2)}px;
    font-weight: 500;
    transition-duration: 100ms;
}
.ls-island-agent-option:hover,
.ls-island-agent-option:focus {
    background-color: ${chipHoverBg};
    border-color: ${rimShimmer};
}
.ls-island-agent-option:active { background-color: rgba(87,215,232,0.24); }
.ls-island-agent-option-row { spacing: 10px; }
.ls-island-agent-option-arrow { color: ${fgMuted}; }
.ls-island-agent-rows { spacing: 6px; padding: 2px 0; }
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
    font-size: ${cardFontPx + 2}px;
    font-weight: 700;
    color: ${fgPrimary};
}

.ls-island-card-tag {
    font-size: ${Math.max(12, cardFontPx - 4)}px;
    font-weight: 600;
    padding: 3px 10px;
    border-radius: 999px;
    background-color: ${chipBg};
    color: ${fgPrimary};
}

.ls-island-card-mid {
    spacing: 8px;
}

.ls-island-card-sub {
    font-size: ${Math.max(13, cardFontPx - 1)}px;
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
    transition-duration: 140ms;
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
    transition-duration: 140ms;
}

.ls-island-mini-play:hover {
    opacity: 0.90;
}

.ls-island-mini-action {
    height: 36px;
    padding: 0 15px;
    border-radius: 999px;
    font-size: ${Math.max(13, cardFontPx - 3)}px;
    font-weight: 600;
    background-color: ${chipBg};
    color: ${fgPrimary};
    transition-duration: 140ms;
}

.ls-island-mini-action:hover {
    background-color: ${chipHoverBg};
}

.ls-island-mini-close {
    width: 34px;
    height: 34px;
    padding: 0;
    border-radius: 999px;
    background-color: ${chipBg};
    color: ${fgMuted};
    transition-duration: 140ms;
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
    transition-duration: 140ms;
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
    transition-duration: 140ms;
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
.ls-island-weather-hero { spacing: 12px; padding: 8px; }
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
    transition-duration: 120ms;
}

.ls-island-tool-icon-btn:hover,
.ls-island-tool-icon-btn-active {
    background-color: ${chipHoverBg};
    color: ${fgPrimary};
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
    transition-duration: 140ms;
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
        const [tr, tg, tb, ta] = parseRgbaColor(activeTintStr, [1, 1, 1, 0.22]);
        const r255 = Math.round(tr * 255);
        const g255 = Math.round(tg * 255);
        const b255 = Math.round(tb * 255);

        const [ptr, ptg, ptb] = parseRgbaColor(config.topBarTintColor, [0.09, 0.11, 0.14, 0.24]);
        const pr255 = Math.round(ptr * 255);
        const pg255 = Math.round(ptg * 255);
        const pb255 = Math.round(ptb * 255);
        const panelAlpha = Math.max(0.0, Math.min(0.85, Number(config.topBarOpacity) ?? 0.38));

        const shimmer = resolveShimmerColors(config);
        const sr = Math.round(shimmer.primary[0] * 255);
        const sg = Math.round(shimmer.primary[1] * 255);
        const sb = Math.round(shimmer.primary[2] * 255);
        const shimBorderAlpha = Math.min(0.85, 0.24 + shimmer.intensity * 0.45);

        const radius = Math.max(6, Number(config.cornerRadius) || 22);
        const spec = Math.max(0.06, Number(config.specularStrength) || 0.26);
        const borderStrength = Math.max(0.1, Number(config.edgeBorder) || 0.45);
        const tintAlpha = Math.max(0.05, Math.min(0.65, Number(config.tintStrength) * 0.85 + ta * 0.35));
        const durationMs = config.reduceMotion ? 0 : Math.max(80, Number(config.springDurationMs) || 190);

        const rimHighlight = `rgba(255, 255, 255, ${(0.22 + spec * 0.55).toFixed(3)})`;
        const shimmerEnabled = config.shimmerStyle !== 'none' && shimmer.intensity > 0.001;
        const rimShimmer = shimmerEnabled
            ? `rgba(${sr}, ${sg}, ${sb}, ${shimBorderAlpha.toFixed(3)})`
            : rimHighlight;
        const rimSide = `rgba(255, 255, 255, ${(0.12 + borderStrength * 0.25).toFixed(3)})`;
        const rimBottom = dark
            ? `rgba(255, 255, 255, ${(0.08 + spec * 0.22).toFixed(3)})`
            : `rgba(18, 22, 28, ${(0.08 + borderStrength * 0.14).toFixed(3)})`;
        const surfaceTint = `rgba(${r255}, ${g255}, ${b255}, ${tintAlpha.toFixed(3)})`;
        const cardSurface = dark
            ? `rgba(38, 42, 52, ${(0.36 + tintAlpha * 0.45).toFixed(3)})`
            : `rgba(255, 255, 255, ${(0.42 + tintAlpha * 0.45).toFixed(3)})`;
        const cardHover = dark
            ? `rgba(255, 255, 255, ${(0.14 + spec * 0.28).toFixed(3)})`
            : `rgba(255, 255, 255, ${(0.58 + spec * 0.24).toFixed(3)})`;

        const islandCss = this._buildIslandCss(config, effectiveMode, {
            dark, rimHighlight, rimSide, rimBottom, rimShimmer,
            cardSurface, spec, durationMs,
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
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
}

.lgs-glass-preview-card {
    border-radius: ${Math.max(10, radius - 6)}px;
    border: 1px solid rgba(255, 255, 255, 0.18);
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
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
}

.lgs-glass-notification.lgs-hovered {
    border-top-color: ${rimShimmer};
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-glass-popover {
    border-radius: ${Math.min(34, radius + 4)}px;
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
}

/* Compound selectors beat BMS's important border/shadow reset. */
.lgs-glass-popover.bms-popup-liquid-glass,
.lgs-glass-notification.bms-popup-liquid-glass,
.lgs-glass-preview.bms-popup-liquid-glass {
    border-top: 1px solid ${rimHighlight} !important;
    border-left: 1px solid ${rimSide} !important;
    border-right: 1px solid ${rimSide} !important;
    border-bottom: 1px solid ${rimBottom} !important;
    box-shadow: inset 0 1px 0 0 ${rimHighlight} !important;
}

.lgs-menu-item {
    border-radius: 99px;
    transition-duration: ${durationMs}ms;
}

.lgs-menu-item.lgs-hovered {
    background-color: rgba(255, 255, 255, 0.12);
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-menu-item.lgs-pressed {
    background-color: rgba(255, 255, 255, 0.20);
    box-shadow: inset 0 0 0 1px ${rimShimmer};
}

.lgs-glass-search,
.lgs-glass-folder {
    background-color: ${surfaceTint};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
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

/* Top Bar: Ultra-low-power static glass + touch liquid pills */
.lgs-panel-static {
    margin: 0;
    border-radius: 0;
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${panelAlpha.toFixed(3)});
    border-bottom: 1px solid ${rimSide};
    box-shadow: inset 0 -1px 0 0 rgba(255, 255, 255, 0.14);
    transition-duration: ${durationMs}ms;
}

.lgs-panel-static.lgs-panel-static-solid {
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${Math.min(0.88, panelAlpha + 0.18).toFixed(3)});
}

.lgs-panel-static.lgs-hovered {
    border-bottom-color: ${rimShimmer};
}

.lgs-panel-floating {
    margin: 4px 10px 0 10px;
    border-radius: 16px;
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${panelAlpha.toFixed(3)});
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: inset 0 1px 0 0 ${rimHighlight};
    transition-duration: ${durationMs}ms;
}

.lgs-panel-floating.lgs-hovered {
    border-top-color: ${rimShimmer};
}

.lgs-panel-button {
    border-radius: 99px;
    transition-duration: ${durationMs}ms;
}

.lgs-panel-button.lgs-hovered {
    background-color: rgba(255, 255, 255, ${(0.14 + spec * 0.22).toFixed(3)});
    box-shadow: inset 0 1px 0 0 ${rimShimmer};
}

.lgs-panel-button.lgs-pressed {
    background-color: rgba(255, 255, 255, ${(0.22 + spec * 0.28).toFixed(3)});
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
            this._unload(this._loadedTheme ?? theme);

            if (effectiveMode === 'paused' && config.islandEnabled === false)
                return;

            GLib.mkdir_with_parents(this._cacheDir, 0o755);
            const css = this._buildCss(config, effectiveMode);
            GLib.file_set_contents(this._cssPath, css);

            const file = Gio.File.new_for_path(this._cssPath);
            try {
                theme.load_stylesheet(file);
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
