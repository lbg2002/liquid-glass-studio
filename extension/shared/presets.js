import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const MODE_RANK = {
    paused: 0,
    'eco-css': 1,
    'touch-only': 2,
    adaptive: 3,
};

function capMode(currentMode, cap) {
    const curRank = MODE_RANK[currentMode] ?? MODE_RANK['touch-only'];
    const capRank = MODE_RANK[cap] ?? MODE_RANK['touch-only'];
    return curRank <= capRank ? currentMode : cap;
}

/**
 * Load canonical preset definitions from extension/shared/presets.json.
 */
export function loadPresets(baseDirUri = import.meta.url) {
    const resolvedUri = GLib.uri_resolve_relative(baseDirUri, './presets.json', GLib.UriFlags.NONE);
    const [filePath] = GLib.filename_from_uri(resolvedUri);
    const file = Gio.File.new_for_path(filePath);
    const [ok, contents] = file.load_contents(null);
    if (!ok)
        return [];
    const text = new TextDecoder('utf-8').decode(contents);
    const parsed = JSON.parse(text);
    return Array.isArray(parsed.presets) ? parsed.presets : [];
}

/**
 * Parse an RGBA/RGB CSS color string into normalized [r, g, b, a] floats.
 */
export function parseRgbaColor(colorStr, fallback = [1, 1, 1, 0.22]) {
    if (typeof colorStr !== 'string')
        return fallback;
    const m = colorStr.trim().match(
        /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$/i
    );
    if (m) {
        const r = Math.min(255, Math.max(0, Number(m[1]))) / 255;
        const g = Math.min(255, Math.max(0, Number(m[2]))) / 255;
        const b = Math.min(255, Math.max(0, Number(m[3]))) / 255;
        const a = m[4] !== undefined ? Math.min(1, Math.max(0, Number(m[4]))) : 1;
        return [r, g, b, a];
    }
    const hex = colorStr.trim().match(/^#([0-9a-f]{6}|[0-9a-f]{8})$/i);
    if (hex) {
        const raw = hex[1];
        const r = parseInt(raw.slice(0, 2), 16) / 255;
        const g = parseInt(raw.slice(2, 4), 16) / 255;
        const b = parseInt(raw.slice(4, 6), 16) / 255;
        const a = raw.length === 8 ? parseInt(raw.slice(6, 8), 16) / 255 : 1;
        return [r, g, b, a];
    }
    return fallback;
}

/**
 * Resolve shimmer mode and normalized RGB colors from configuration.
 * mode: 0 = crystal/white, 1 = dual-color gradient, 2 = rainbow prism
 */
export function resolveShimmerColors(config) {
    const style = config?.shimmerStyle || 'aurora';
    const intensity = Math.max(0, Math.min(1, Number(config?.shimmerIntensity ?? 0.55)));
    if (style === 'none') {
        return {
            mode: 0,
            primary: [1, 1, 1],
            secondary: [1, 1, 1],
            intensity: 0,
        };
    }
    if (style === 'crystal') {
        return {
            mode: 0,
            primary: [1, 1, 1],
            secondary: [0.88, 0.96, 1.0],
            intensity,
        };
    }
    if (style === 'aurora') {
        return {
            mode: 1,
            primary: [0.45, 0.78, 1.0],
            secondary: [0.78, 0.53, 1.0],
            intensity,
        };
    }
    if (style === 'warm-gold') {
        return {
            mode: 1,
            primary: [1.0, 0.84, 0.52],
            secondary: [0.95, 0.62, 0.42],
            intensity,
        };
    }
    if (style === 'prism') {
        return {
            mode: 2,
            primary: [0.55, 0.86, 1.0],
            secondary: [1.0, 0.62, 0.86],
            intensity,
        };
    }
    const p = parseRgbaColor(config?.shimmerPrimaryColor, [0.45, 0.78, 1.0, 0.95]);
    const s = parseRgbaColor(config?.shimmerSecondaryColor, [0.78, 0.53, 1.0, 0.95]);
    return {
        mode: 1,
        primary: [p[0], p[1], p[2]],
        secondary: [s[0], s[1], s[2]],
        intensity,
    };
}

/**
 * Resolve effective render mode and human-readable Chinese status reason
 * from user configuration and current UPower / PowerProfiles state.
 */
export function resolveEffectivePowerMode(config, powerState) {
    const enabled = Boolean(config.enabled);
    const renderMode = MODE_RANK[config.renderMode] !== undefined
        ? config.renderMode
        : 'touch-only';
    const batteryAutoDowngrade = Boolean(config.batteryAutoDowngrade);
    const batteryTargetMode = MODE_RANK[config.batteryTargetMode] !== undefined
        ? config.batteryTargetMode
        : 'touch-only';
    const lowBatteryThreshold = Number.isFinite(Number(config.lowBatteryThreshold))
        ? Number(config.lowBatteryThreshold)
        : 25;
    const lowBatteryMode = config.lowBatteryMode === 'paused' ? 'paused' : 'eco-css';
    const respectPowerSaver = Boolean(config.respectPowerSaver);

    const onBattery = Boolean(powerState?.onBattery);
    const batteryPercent = Number.isFinite(Number(powerState?.batteryPercent))
        ? Number(powerState.batteryPercent)
        : -1;
    const powerProfile = powerState?.powerProfile || 'balanced';

    if (!enabled) {
        return {
            mode: 'paused',
            reason: '已手动暂停液态玻璃效果',
            downgraded: true,
        };
    }

    if (respectPowerSaver && powerProfile === 'power-saver') {
        const target = onBattery && lowBatteryMode === 'paused' ? 'paused' : 'eco-css';
        const effective = capMode(renderMode, target);
        return {
            mode: effective,
            reason: effective === 'paused'
                ? '系统处于省电模式，已自动暂停液态玻璃渲染'
                : '系统处于省电模式，已自动降级为纯 CSS 零着色器玻璃',
            downgraded: effective !== renderMode,
        };
    }

    if (onBattery && batteryPercent >= 0 && batteryPercent <= lowBatteryThreshold) {
        const effective = capMode(renderMode, lowBatteryMode);
        const pctStr = Math.round(batteryPercent);
        return {
            mode: effective,
            reason: `低电量 (${pctStr}% ≤ ${lowBatteryThreshold}%)，自动降级为${effective === 'paused' ? '暂停渲染' : '纯 CSS 省电玻璃'}`,
            downgraded: effective !== renderMode,
        };
    }

    if (onBattery && batteryAutoDowngrade) {
        const effective = capMode(renderMode, batteryTargetMode);
        if (effective !== renderMode) {
            return {
                mode: effective,
                reason: `电池供电中，自动限制为${effective === 'touch-only' ? '触碰即渲模式' : effective === 'eco-css' ? '纯 CSS 省电模式' : '暂停模式'}`,
                downgraded: true,
            };
        }
        return {
            mode: effective,
            reason: effective === 'touch-only'
                ? '电池供电 · 触碰即渲（闲置 0 GPU 开销）'
                : effective === 'eco-css'
                    ? '电池供电 · 纯 CSS 超轻省电模式'
                    : '电池供电 · 动态液态玻璃模式',
            downgraded: false,
        };
    }

    const modeLabels = {
        'touch-only': '触碰即渲 · 闲置零渲染（默认低功耗）',
        adaptive: '智能动态折射 · 全时液态玻璃',
        'eco-css': '纯 CSS 省电玻璃 · 零着色器开销',
        paused: '已暂停渲染',
    };

    return {
        mode: renderMode,
        reason: `${onBattery ? '电池供电' : '交流电源'} · ${modeLabels[renderMode] ?? modeLabels['touch-only']}`,
        downgraded: false,
    };
}
