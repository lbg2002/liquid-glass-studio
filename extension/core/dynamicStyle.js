import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import { parseRgbaColor, resolveShimmerColors } from '../shared/presets.js';

export class DynamicStyle {
    constructor() {
        this._cacheDir = GLib.build_filenamev([GLib.get_user_cache_dir(), 'liquid-glass-studio']);
        this._cssPath = GLib.build_filenamev([this._cacheDir, 'dynamic.css']);
        this._loadedFile = null;
        this._interfaceSettings = new Gio.Settings({ schema_id: 'org.gnome.desktop.interface' });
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
        const pillMaxW = Math.max(160, Math.min(480, Number(config.islandCompactMaxWidth) || 280));
        const pillBg = paused
            ? (dark ? 'rgba(18, 22, 30, 0.92)' : 'rgba(246, 249, 255, 0.94)')
            : (dark ? 'rgba(16, 20, 28, 0.70)' : 'rgba(248, 251, 255, 0.76)');
        const pillHoverBg = paused
            ? (dark ? 'rgba(28, 34, 46, 0.96)' : 'rgba(255, 255, 255, 0.98)')
            : (dark ? 'rgba(26, 32, 44, 0.84)' : 'rgba(255, 255, 255, 0.90)');
        const cardBg = paused
            ? (dark ? 'rgba(20, 24, 34, 0.96)' : 'rgba(250, 252, 255, 0.98)')
            : (dark ? 'rgba(22, 26, 36, 0.82)' : 'rgba(248, 251, 255, 0.88)');
        const fgPrimary = dark ? '#F7F9FC' : '#141923';
        const fgMuted = dark ? 'rgba(244, 247, 250, 0.66)' : 'rgba(20, 25, 35, 0.64)';
        const chipBg = dark ? 'rgba(255, 255, 255, 0.11)' : 'rgba(18, 24, 36, 0.08)';
        const chipHoverBg = dark ? 'rgba(255, 255, 255, 0.21)' : 'rgba(18, 24, 36, 0.16)';
        const trackBg = dark ? 'rgba(255, 255, 255, 0.16)' : 'rgba(18, 24, 36, 0.14)';
        const shadowPill = dark
            ? '0 4px 14px rgba(0, 0, 0, 0.28)'
            : '0 4px 14px rgba(15, 23, 42, 0.12)';
        const shadowCard = dark
            ? '0 6px 16px rgba(0, 0, 0, 0.34)'
            : '0 6px 16px rgba(15, 23, 42, 0.16)';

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
    background-color: ${pillBg};
    border-radius: 999px;
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: ${shadowPill};
    padding: 2px 11px 2px 4px;
    margin: 2px 2px;
    spacing: 7px;
    transition-duration: ${durationMs}ms;
}

.ls-island-btn:hover .ls-island-pill {
    background-color: ${pillHoverBg};
    border-top-color: ${rimShimmer};
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.28);
}

.ls-island-cover-sm {
    width: 18px;
    height: 18px;
    border-radius: 999px;
    background-size: cover;
    background-color: ${chipBg};
}

.ls-island-pill-label {
    max-width: ${pillMaxW}px;
    font-size: 0.92em;
    font-weight: 500;
    color: ${fgPrimary};
}

.ls-island-status-dot {
    width: 6px;
    height: 6px;
    border-radius: 999px;
    margin-left: 1px;
}

.ls-island-unread-badge {
    min-width: 15px;
    height: 15px;
    padding: 0 5px;
    border-radius: 999px;
    font-size: 0.72em;
    font-weight: 700;
    background-color: #FF9F0A;
    color: #141923;
}

.ls-island-overlay {
    width: 400px;
    padding: 0;
    spacing: 4px;
    background-color: transparent;
}

.ls-island-scroll {
    max-height: 376px;
    background-color: transparent;
    border: none;
    box-shadow: none;
}

.ls-island-stack {
    padding: 8px 16px 18px 16px;
    spacing: 8px;
}

.ls-island-card-item {
    width: 344px;
    height: 58px;
    min-height: 58px;
    max-height: 58px;
    padding: 8px 11px;
    spacing: 10px;
    border-radius: 22px;
    background-color: ${cardBg};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: ${shadowCard};
    color: ${fgPrimary};
    transition-duration: ${durationMs}ms;
}

.ls-island-card-icon-btn {
    width: 44px;
    height: 44px;
    min-width: 44px;
    min-height: 44px;
    padding: 0;
    margin: 0;
    border-radius: 11px;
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
    width: 44px;
    height: 44px;
    border-radius: 11px;
    background-size: cover;
}

.ls-island-card-center {
    spacing: 2px;
}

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
    spacing: 6px;
}

.ls-island-card-title {
    font-size: 0.94em;
    font-weight: 700;
    color: ${fgPrimary};
}

.ls-island-card-tag {
    font-size: 0.68em;
    font-weight: 600;
    padding: 1px 7px;
    border-radius: 999px;
    background-color: ${chipBg};
    color: ${fgPrimary};
}

.ls-island-card-mid {
    spacing: 6px;
}

.ls-island-card-sub {
    font-size: 0.80em;
    color: ${fgMuted};
}

.ls-island-card-time {
    font-size: 0.72em;
    font-variant-numeric: tabular-nums;
    color: ${fgMuted};
}

.ls-island-mini-progress-hit {
    height: 12px;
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
    width: 9px;
    height: 9px;
    border-radius: 999px;
    background-color: #FFFFFF;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
}

.ls-island-card-right {
    spacing: 5px;
}

.ls-island-mini-ctrl {
    width: 26px;
    height: 26px;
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
    width: 32px;
    height: 32px;
    border-radius: 999px;
    padding: 0;
    transition-duration: 140ms;
}

.ls-island-mini-play:hover {
    opacity: 0.90;
}

.ls-island-mini-action {
    height: 26px;
    padding: 0 9px;
    border-radius: 999px;
    font-size: 0.76em;
    font-weight: 600;
    background-color: ${chipBg};
    color: ${fgPrimary};
    transition-duration: 140ms;
}

.ls-island-mini-action:hover {
    background-color: ${chipHoverBg};
}

.ls-island-mini-close {
    width: 26px;
    height: 26px;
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
    height: 24px;
    padding: 0 8px;
    border-radius: 999px;
    font-size: 0.74em;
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
    width: 24px;
    height: 24px;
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
    width: 280px;
    padding: 8px 14px;
    spacing: 10px;
    border-radius: 999px;
    background-color: ${cardBg};
    border-top: 1px solid ${rimHighlight};
    border-left: 1px solid ${rimSide};
    border-right: 1px solid ${rimSide};
    border-bottom: 1px solid ${rimBottom};
    box-shadow: ${shadowCard};
    color: ${fgPrimary};
}

.ls-island-osd-label {
    font-size: 0.84em;
    font-weight: 600;
    color: ${fgPrimary};
}

.ls-island-osd-val {
    font-size: 0.76em;
    font-variant-numeric: tabular-nums;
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
        const panelAlpha = Math.max(0.0, Math.min(0.85, Number(config.topBarOpacity) ?? 0.24));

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
    background-color: rgba(${pr255}, ${pg255}, ${pb255}, ${panelAlpha.toFixed(3)});
    border-bottom: 1px solid ${rimSide};
    box-shadow: inset 0 -1px 0 0 rgba(255, 255, 255, 0.14);
    transition-duration: ${durationMs}ms;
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
        const theme = St.ThemeContext.get_for_stage(global.stage).get_theme();
        this._unload(theme);

        if (effectiveMode === 'paused' && config.islandEnabled === false)
            return;

        GLib.mkdir_with_parents(this._cacheDir, 0o755);
        const css = this._buildCss(config, effectiveMode);
        GLib.file_set_contents(this._cssPath, css);

        const file = Gio.File.new_for_path(this._cssPath);
        try {
            theme.load_stylesheet(file);
            this._loadedFile = file;
        } catch (_err) {
            this._loadedFile = null;
        }
    }

    _unload(theme) {
        if (!this._loadedFile)
            return;
        try {
            theme.unload_stylesheet(this._loadedFile);
        } catch (_e) {
            // Ignore already unloaded stylesheet
        }
        this._loadedFile = null;
    }

    destroy() {
        const theme = St.ThemeContext.get_for_stage(global.stage).get_theme();
        this._unload(theme);
        this._interfaceSettings = null;
    }
}
