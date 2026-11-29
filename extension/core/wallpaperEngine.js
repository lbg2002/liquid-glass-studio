import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

function palette(pixbuf, isDark) {
    const pixels = pixbuf.get_pixels();
    const channels = pixbuf.get_n_channels();
    const stride = pixbuf.get_rowstride();
    const buckets = new Map();
    const average = [0, 0, 0];
    let count = 0;
    for (let row = 0; row < pixbuf.get_height(); row++) {
        for (let col = 0; col < pixbuf.get_width(); col++) {
            const offset = row * stride + col * channels;
            if (channels === 4 && pixels[offset + 3] < 128)
                continue;
            const rgb = [pixels[offset], pixels[offset + 1], pixels[offset + 2]];
            const max = Math.max(...rgb);
            const min = Math.min(...rgb);
            const saturation = max ? (max - min) / max : 0;
            rgb.forEach((value, index) => average[index] += value);
            count++;
            if (max < 45 || min > 235 || saturation < 0.18)
                continue;
            const key = rgb.map(value => value >> 5).join(':');
            const bucket = buckets.get(key) ?? {weight: 0, count: 0, sum: [0, 0, 0]};
            bucket.weight += saturation * (0.5 + max / 510);
            bucket.count++;
            rgb.forEach((value, index) => bucket.sum[index] += value);
            buckets.set(key, bucket);
        }
    }
    if (!count)
        return null;
    const best = [...buckets.values()].reduce((winner, bucket) =>
        !winner || bucket.weight > winner.weight ? bucket : winner, null);
    const rgb = (best?.sum ?? average).map(value => Math.round(value / (best?.count ?? count)));
    const tint = (base, mix, alpha) => `rgba(${rgb.map(value => Math.round(base * (1 - mix) + value * mix)).join(', ')}, ${alpha})`;
    const darkTintColor = tint(19, 0.28, 0.66);
    return {
        accentHex: `#${rgb.map(value => value.toString(16).padStart(2, '0')).join('')}`,
        tintColor: isDark ? darkTintColor : tint(245, 0.22, 0.48),
        darkTintColor,
    };
}

function settingsFor(schemaId) {
    const schema = Gio.SettingsSchemaSource.get_default()?.lookup(schemaId, true);
    return schema ? new Gio.Settings({settings_schema: schema}) : null;
}

export class WallpaperEngine {
    constructor({onAdaptiveTheme, onDayNightSwitch} = {}) {
        this._onAdaptiveTheme = onAdaptiveTheme;
        this._onDayNightSwitch = onDayNightSwitch;
        this._wallpaperSignals = [];
        this._interfaceSignal = 0;
        this._idle = 0;
        this._generation = 0;
        this._adaptive = false;
        this._autoPreset = false;
    }

    configure({wallpaperAdaptiveTint = false, autoDayNightPreset = false} = {}) {
        const adaptive = Boolean(wallpaperAdaptiveTint);
        const autoPreset = Boolean(autoDayNightPreset);
        const adaptiveChanged = adaptive !== this._adaptive;
        const autoChanged = autoPreset !== this._autoPreset;
        this._adaptive = adaptive;
        this._autoPreset = autoPreset;
        if (!autoPreset)
            this._preset = null;
        if (adaptiveChanged && !adaptive)
            this._stopWallpaper();
        try {
            if (adaptive || autoPreset) {
                this._interface ??= settingsFor('org.gnome.desktop.interface');
                if (!this._interfaceSignal && this._interface) {
                    this._interfaceSignal = this._interface.connect('changed::color-scheme', () => this._sync(true));
                }
            } else {
                this._stopInterface();
            }
            if (adaptiveChanged && adaptive) {
                this._background = settingsFor('org.gnome.desktop.background');
                for (const key of ['picture-uri', 'picture-uri-dark']) {
                    if (this._background?.settings_schema.has_key(key))
                        this._wallpaperSignals.push(this._background.connect(`changed::${key}`, () => this._sync(true)));
                }
            }
            if (adaptiveChanged || autoChanged)
                this._sync(adaptiveChanged);
        } catch {
            this._stopWallpaper();
            this._stopInterface();
            this._adaptive = false;
            this._autoPreset = false;
        }
    }

    _sync(refreshWallpaper) {
        const dark = this._interface?.get_string('color-scheme') === 'prefer-dark';
        if (refreshWallpaper && this._adaptive)
            this._queueWallpaper(dark);
        const preset = dark ? 'cyber-night' : 'ios27-clear';
        if (this._autoPreset && this._preset !== preset) {
            this._preset = preset;
            this._onDayNightSwitch?.(preset);
        }
    }

    _cancelWallpaper() {
        this._generation++;
        if (this._idle)
            GLib.Source.remove(this._idle);
        this._idle = 0;
    }

    _queueWallpaper(dark) {
        this._cancelWallpaper();
        if (!this._background)
            return;
        const darkUri = dark && this._background.settings_schema.has_key('picture-uri-dark')
            ? this._background.get_string('picture-uri-dark') : '';
        const uri = darkUri || this._background.get_string('picture-uri');
        if (!uri.startsWith('file:'))
            return;
        const generation = this._generation;
        this._pixbuf ??= import('gi://GdkPixbuf?version=2.0').catch(() => null);
        this._pixbuf.then(module => {
            if (!module || generation !== this._generation)
                return;
            this._idle = GLib.idle_add(GLib.PRIORITY_LOW, () => {
                this._idle = 0;
                try {
                    const [path, hostname] = GLib.filename_from_uri(uri);
                    if (!path || (hostname && hostname !== 'localhost'))
                        return GLib.SOURCE_REMOVE;
                    const pixbuf = module.default.Pixbuf.new_from_file_at_scale(path, 24, 24, false);
                    const theme = palette(pixbuf, dark);
                    if (theme)
                        this._onAdaptiveTheme?.(theme);
                } catch {
                    return GLib.SOURCE_REMOVE;
                }
                return GLib.SOURCE_REMOVE;
            });
        });
    }

    _stopWallpaper() {
        this._cancelWallpaper();
        for (const signal of this._wallpaperSignals)
            this._background.disconnect(signal);
        this._wallpaperSignals.length = 0;
        this._background = null;
    }

    _stopInterface() {
        if (this._interfaceSignal)
            this._interface.disconnect(this._interfaceSignal);
        this._interfaceSignal = 0;
        this._interface = null;
    }

    destroy() {
        this.configure();
    }
}
