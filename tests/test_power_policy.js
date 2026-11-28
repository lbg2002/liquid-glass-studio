import { loadPresets, parseRgbaColor, resolveEffectivePowerMode, resolveShimmerColors } from '../extension/shared/presets.js';

function assert(cond, msg) {
    if (!cond)
        throw new Error(`Assertion failed: ${msg}`);
}

const presets = loadPresets(import.meta.url.replace('/tests/test_power_policy.js', '/extension/shared/presets.js'));
assert(presets.length === 6, `Expected 6 presets, got ${presets.length}`);

const shimAurora = resolveShimmerColors({ shimmerStyle: 'aurora', shimmerIntensity: 0.6 });
assert(shimAurora.mode === 1 && shimAurora.intensity === 0.6, 'Aurora shimmer resolution failed');
const shimPrism = resolveShimmerColors({ shimmerStyle: 'prism', shimmerIntensity: 0.8 });
assert(shimPrism.mode === 2, 'Prism shimmer resolution failed');
const shimNone = resolveShimmerColors({ shimmerStyle: 'none', shimmerIntensity: 0.8 });
assert(shimNone.mode === 0 && shimNone.intensity === 0, 'None shimmer resolution failed');
const shimDefault = resolveShimmerColors({});
assert(shimDefault.mode === 0 && shimDefault.intensity === 0, 'Empty config must default shimmer off');
const ios27Clear = presets.find(p => p.id === 'ios27-clear');
assert(ios27Clear.values['shimmer-style'] === 'none', 'ios27-clear must disable shimmer by default');
assert(ios27Clear.values['shimmer-intensity'] === 0.0, 'ios27-clear must default shimmer-intensity to 0');
assert(ios27Clear.values['shimmer-sweep-on-touch'] === false, 'ios27-clear must default shimmer-sweep-on-touch to false');

const [r, g, b, a] = parseRgbaColor('rgba(205,171,143,0.24)');
assert(Math.abs(r - 205 / 255) < 0.01 && Math.abs(a - 0.24) < 0.01, 'RGBA parsing failed');

const baseCfg = {
    enabled: true,
    renderMode: 'touch-only',
    batteryAutoDowngrade: true,
    batteryTargetMode: 'touch-only',
    lowBatteryThreshold: 25,
    lowBatteryMode: 'eco-css',
    respectPowerSaver: true,
};

// 1. AC balanced -> touch-only
let res = resolveEffectivePowerMode(baseCfg, { onBattery: false, batteryPercent: 90, powerProfile: 'balanced' });
assert(res.mode === 'touch-only' && !res.downgraded, 'AC balanced should remain touch-only');

// 2. AC adaptive -> adaptive
res = resolveEffectivePowerMode({ ...baseCfg, renderMode: 'adaptive' }, { onBattery: false, batteryPercent: 90, powerProfile: 'balanced' });
assert(res.mode === 'adaptive' && !res.downgraded, 'AC adaptive should remain adaptive');

// 3. Battery 65% with adaptive + batteryTargetMode=touch-only -> downgraded to touch-only
res = resolveEffectivePowerMode({ ...baseCfg, renderMode: 'adaptive' }, { onBattery: true, batteryPercent: 65, powerProfile: 'balanced' });
assert(res.mode === 'touch-only' && res.downgraded, 'Battery should cap adaptive to touch-only');

// 4. Battery 18% <= 25% -> downgraded to eco-css
res = resolveEffectivePowerMode(baseCfg, { onBattery: true, batteryPercent: 18, powerProfile: 'balanced' });
assert(res.mode === 'eco-css' && res.downgraded, 'Low battery should downgrade to eco-css');

// 5. Power-saver profile -> eco-css
res = resolveEffectivePowerMode(baseCfg, { onBattery: false, batteryPercent: 100, powerProfile: 'power-saver' });
assert(res.mode === 'eco-css' && res.downgraded, 'Power-saver profile should downgrade to eco-css');

// 6. Disabled -> paused
res = resolveEffectivePowerMode({ ...baseCfg, enabled: false }, { onBattery: false, batteryPercent: 100, powerProfile: 'balanced' });
assert(res.mode === 'paused' && res.downgraded, 'Disabled should pause');

// Live backdrop preferences must not override power-saving caps.
res = resolveEffectivePowerMode({
    ...baseCfg, renderMode: 'adaptive', idleDockBackdrop: 'smart-live',
    popupLiveBackdrop: true, dockLiveBackdropWhenAutohide: true,
}, { onBattery: true, batteryPercent: 10, powerProfile: 'balanced' });
assert(res.mode === 'eco-css' && res.downgraded, 'Live backdrop must respect low-battery cap');

print('ALL_TESTS_PASSED');
