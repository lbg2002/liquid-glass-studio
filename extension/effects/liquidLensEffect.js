import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

const SHARED_TEXTURE_CACHE = new WeakMap();
const SHARED_BOX = new Clutter.ActorBox();
const SHARED_COLOR = new Cogl.Color();

const SHADER_DECLARATIONS = `
uniform float u_size_x;
uniform float u_size_y;
uniform float u_radius;
uniform float u_pointer_x;
uniform float u_pointer_y;
uniform float u_hover;
uniform float u_press;
uniform float u_specular;
uniform float u_fresnel;
uniform float u_angle;
uniform float u_fringing;
uniform float u_tint_r;
uniform float u_tint_g;
uniform float u_tint_b;
uniform float u_tint_a;
uniform float u_edge_glow;

uniform float u_sweep;
uniform float u_sweep_width;
uniform float u_shimmer_intensity;
uniform float u_shimmer_mode;
uniform float u_shim1_r;
uniform float u_shim1_g;
uniform float u_shim1_b;
uniform float u_shim2_r;
uniform float u_shim2_g;
uniform float u_shim2_b;

float lgs_sd_rounded_box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - r;
}

vec3 lgs_shimmer_palette(vec2 uv) {
    if (u_shimmer_mode < 0.5) {
        return vec3(1.0);
    }
    if (u_shimmer_mode < 1.5) {
        float t = clamp(uv.x * 0.78 + uv.y * 0.22, 0.0, 1.0);
        return mix(vec3(u_shim1_r, u_shim1_g, u_shim1_b),
                   vec3(u_shim2_r, u_shim2_g, u_shim2_b), t);
    }
    // Soft pastel prism dispersion palette
    float phase = (uv.x * 0.85 + uv.y * 0.25) * 6.2831853;
    return 0.68 + 0.32 * cos(phase + vec3(0.0, 2.094, 4.188));
}

vec4 lgs_liquid_lens() {
    vec2 uv = cogl_tex_coord_in[0].st;
    vec2 size = vec2(max(2.0, u_size_x), max(2.0, u_size_y));
    vec2 half_size = size * 0.5;
    float radius = clamp(u_radius, 2.0, min(half_size.x, half_size.y));
    vec2 pos = uv * size;
    vec2 centered = pos - half_size;

    float dist = lgs_sd_rounded_box(centered, half_size, radius);
    float inside = 1.0 - smoothstep(-1.0, 0.8, dist);
    if (inside <= 0.001)
        return vec4(0.0);

    float edge_dist = max(0.0, -dist);

    vec2 q = abs(centered) - half_size + vec2(radius);
    vec2 grad = length(max(q, vec2(0.0))) > 0.0001
        ? normalize(max(q, vec2(0.0))) * sign(centered)
        : (q.x > q.y ? vec2(sign(centered.x), 0.0) : vec2(0.0, sign(centered.y)));

    float rad = u_angle * 0.0174532925;
    vec2 light_dir = vec2(sin(rad), -cos(rad));
    float dir_align = abs(dot(grad, light_dir));

    float rim_width = mix(6.5, 4.2, u_press);
    float rim_band = exp(-edge_dist / max(1.0, rim_width));
    float crisp_ring = smoothstep(2.4, 0.0, abs(edge_dist - mix(1.0, 1.4, u_press)));

    float fresnel_term = rim_band * (0.28 + 0.72 * pow(dir_align, 1.35)) * u_fresnel;

    // Pointer-following radial specular lens sheen
    vec2 pointer_px = vec2(u_pointer_x, u_pointer_y) * size;
    float d_ptr = length(pos - pointer_px);
    float lens_radius = max(36.0, min(size.x, size.y) * 0.92);
    float radial = exp(-(d_ptr * d_ptr) / (2.0 * lens_radius * lens_radius * 0.24));

    float sheen = radial * (0.14 + 0.55 * rim_band) * (0.45 + 0.55 * u_specular);
    float press_ring = crisp_ring * u_press * (0.42 + 0.48 * u_specular);
    float outer_bevel = crisp_ring * (0.16 + 0.34 * u_specular) * max(u_hover, u_press);

    // Subtle chromatic dispersion on rim
    vec3 prism = vec3(
        1.0 + 0.26 * u_fringing * rim_band,
        1.0 + 0.06 * u_fringing * rim_band,
        1.0 + 0.34 * u_fringing * rim_band
    );

    vec3 tint_rgb = vec3(u_tint_r, u_tint_g, u_tint_b);
    vec3 shim_rgb = lgs_shimmer_palette(uv);
    vec3 base_spec = mix(vec3(1.0), tint_rgb * 1.12 + vec3(0.25), 0.22 * u_edge_glow) * prism;
    vec3 rim_color = mix(base_spec, shim_rgb, clamp(u_shimmer_intensity * 0.75, 0.0, 0.85));

    // One-shot diagonal shimmer sweep on hover/press (never loops when idle)
    float sweep_mask = smoothstep(-0.34, -0.10, u_sweep) * (1.0 - smoothstep(1.12, 1.38, u_sweep));
    float diag = uv.x * 0.82 + uv.y * 0.18;
    float sw = max(0.06, u_sweep_width);
    float sweep_band = exp(-pow((diag - u_sweep) / sw, 2.0)) * sweep_mask;
    float sweep_glow = sweep_band * (0.16 + 0.84 * rim_band) * u_shimmer_intensity;

    float intensity = (fresnel_term * 0.30 * u_hover) + sheen * u_hover + outer_bevel + press_ring;
    float fill_alpha = (0.04 * u_hover + 0.06 * u_press) * (0.4 + 0.6 * u_tint_a);

    vec3 out_rgb = rim_color * intensity + shim_rgb * sweep_glow + tint_rgb * fill_alpha;
    float out_alpha = clamp((intensity + sweep_glow + fill_alpha) * inside, 0.0, 0.78);
    return vec4(out_rgb * inside, out_alpha);
}
`;

let sharedSnippet = null;
function getSharedSnippet() {
    if (!sharedSnippet) {
        sharedSnippet = Cogl.Snippet.new(
            Cogl.SnippetHook.FRAGMENT,
            SHADER_DECLARATIONS,
            null
        );
        sharedSnippet.set_replace(
            'vec4 _lgs_lens_out = lgs_liquid_lens();\n' +
            'if (_lgs_lens_out.a <= 0.001) discard;\n' +
            'cogl_color_out = _lgs_lens_out;'
        );
    }
    return sharedSnippet;
}

function getSharedTexture(context) {
    let tex = SHARED_TEXTURE_CACHE.get(context);
    if (tex)
        return tex;
    tex = Cogl.Texture2D.new_with_size(context, 1, 1);
    tex.set_components(Cogl.TextureComponents.RGBA);
    tex.allocate();
    SHARED_TEXTURE_CACHE.set(context, tex);
    return tex;
}

export const LiquidLensOverlayEffect = GObject.registerClass({
    GTypeName: 'LgsLiquidLensOverlayEffect',
}, class LiquidLensOverlayEffect extends Clutter.Effect {
    _init(params = {}) {
        super._init();
        this._active = false;
        this._shaderUnsupported = false;
        this._pipeline = null;
        this._context = null;
        this._uniformLocs = null;

        this._hover = 0;
        this._hoverTarget = 0;
        this._press = 0;
        this._pressTarget = 0;
        this._pointerX = 0.5;
        this._pointerY = 0.5;
        this._durationMs = 190;

        this._sweep = -0.4;
        this._sweepActive = false;
        this._sweepDurationMs = 380;

        this._animTimerId = 0;
        this._lastTickUs = 0;

        this._params = {
            radius: 18,
            specular: 0.26,
            fresnel: 0.85,
            angle: 0,
            fringing: 0.10,
            tint: [1, 1, 1, 0.22],
            edgeGlow: 0.38,
            pressBoost: 0.35,
            shimmerMode: 0,
            shimmerPrimary: [0.45, 0.78, 1.0],
            shimmerSecondary: [0.78, 0.53, 1.0],
            shimmerIntensity: 0.0,
            sweepWidth: 0.28,
            ...params,
        };
    }

    updateParams(params) {
        Object.assign(this._params, params);
        if ((this._params.shimmerIntensity ?? 0) <= 0.001) {
            this._sweepActive = false;
            this._sweep = -0.4;
        }
        if (this._hover > 0.002 || this._press > 0.002 || this._sweepActive)
            this.queue_repaint();
    }

    setDurationMs(ms) {
        this._durationMs = Math.max(60, Math.min(450, Number(ms) || 190));
    }

    setPointerNormalized(nx, ny) {
        const cx = Math.max(0, Math.min(1, nx));
        const cy = Math.max(0, Math.min(1, ny));
        if (Math.abs(cx - this._pointerX) < 0.005 && Math.abs(cy - this._pointerY) < 0.005)
            return;
        this._pointerX = cx;
        this._pointerY = cy;
        if (this._active && (this._hover > 0.002 || this._press > 0.002 || this._sweepActive))
            this.queue_repaint();
    }

    triggerSweep(durationMs = 380) {
        if ((this._params.shimmerIntensity ?? 0) <= 0.001)
            return;
        this._sweepDurationMs = Math.max(140, Math.min(900, Number(durationMs) || 380));
        this._sweep = -0.35;
        this._sweepActive = true;
        this._active = true;
        this._ensureAnimLoop();
    }

    setHoverTarget(active) {
        const target = active ? 1 : 0;
        if (this._hoverTarget === target && Math.abs(this._hover - target) < 0.004)
            return;
        this._hoverTarget = target;
        if (active)
            this._active = true;
        this._ensureAnimLoop();
    }

    setPressTarget(pressed) {
        const target = pressed ? 1 : 0;
        if (this._pressTarget === target && Math.abs(this._press - target) < 0.004)
            return;
        this._pressTarget = target;
        if (pressed)
            this._active = true;
        this._ensureAnimLoop();
    }

    get isIdle() {
        return !this._sweepActive && this._hoverTarget === 0 && this._pressTarget === 0
            && this._hover <= 0.002 && this._press <= 0.002;
    }

    _ensureAnimLoop() {
        if (this._animTimerId)
            return;
        this._lastTickUs = GLib.get_monotonic_time();
        this._animTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
            const actor = this.get_actor();
            if (!actor) {
                this._animTimerId = 0;
                this._sweepActive = false;
                return GLib.SOURCE_REMOVE;
            }
            const now = GLib.get_monotonic_time();
            const dtMs = Math.max(1, Math.min(64, (now - this._lastTickUs) / 1000));
            this._lastTickUs = now;

            const tauHover = Math.max(28, this._durationMs * 0.34);
            const tauPress = 34;
            const alphaHover = 1 - Math.exp(-dtMs / tauHover);
            const alphaPress = 1 - Math.exp(-dtMs / tauPress);

            this._hover += (this._hoverTarget - this._hover) * alphaHover;
            this._press += (this._pressTarget - this._press) * alphaPress;

            if (Math.abs(this._hoverTarget - this._hover) < 0.004)
                this._hover = this._hoverTarget;
            if (Math.abs(this._pressTarget - this._press) < 0.004)
                this._press = this._pressTarget;

            if (this._sweepActive) {
                const span = 1.77; // -0.35 -> 1.42
                this._sweep += (dtMs / this._sweepDurationMs) * span;
                if (this._sweep >= 1.42) {
                    this._sweep = 1.42;
                    this._sweepActive = false;
                }
            }

            this.queue_repaint();

            if (!this._sweepActive && this._hover === this._hoverTarget && this._press === this._pressTarget) {
                if (this._hover === 0 && this._press === 0)
                    this._active = false;
                this._animTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    _stopAnimLoop() {
        if (this._animTimerId) {
            GLib.source_remove(this._animTimerId);
            this._animTimerId = 0;
        }
        this._sweepActive = false;
    }

    _ensurePipeline(context) {
        if (this._shaderUnsupported)
            return null;
        if (this._pipeline && this._context === context)
            return this._pipeline;

        try {
            const pipeline = Cogl.Pipeline.new(context);
            pipeline.set_layer_texture(0, getSharedTexture(context));
            pipeline.set_layer_filters(0, Cogl.PipelineFilter.NEAREST, Cogl.PipelineFilter.NEAREST);
            pipeline.set_blend('RGBA = ADD(SRC_COLOR, DST_COLOR*(1-SRC_COLOR[A]))');
            pipeline.add_snippet(getSharedSnippet());

            const uniformNames = [
                'u_size_x', 'u_size_y', 'u_radius',
                'u_pointer_x', 'u_pointer_y',
                'u_hover', 'u_press',
                'u_specular', 'u_fresnel', 'u_angle',
                'u_fringing', 'u_tint_r', 'u_tint_g', 'u_tint_b', 'u_tint_a',
                'u_edge_glow',
                'u_sweep', 'u_sweep_width', 'u_shimmer_intensity', 'u_shimmer_mode',
                'u_shim1_r', 'u_shim1_g', 'u_shim1_b',
                'u_shim2_r', 'u_shim2_g', 'u_shim2_b',
            ];
            const locs = {};
            for (const name of uniformNames)
                locs[name] = pipeline.get_uniform_location(name);

            this._pipeline = pipeline;
            this._context = context;
            this._uniformLocs = locs;
            return pipeline;
        } catch (_err) {
            this._shaderUnsupported = true;
            this._pipeline = null;
            return null;
        }
    }

    _uploadUniforms(actor) {
        const p = this._pipeline;
        const l = this._uniformLocs;
        if (!p || !l)
            return;

        const set1f = (name, val) => {
            const loc = l[name];
            if (loc !== undefined && loc >= 0)
                p.set_uniform_1f(loc, val);
        };

        const tint = this._params.tint || [1, 1, 1, 0.22];
        const shim1 = this._params.shimmerPrimary || [0.45, 0.78, 1.0];
        const shim2 = this._params.shimmerSecondary || [0.78, 0.53, 1.0];
        const pressBoost = this._params.pressBoost ?? 0.35;
        const boostedSpecular = Math.min(1.0, (this._params.specular ?? 0.26) + this._press * pressBoost);

        let sf = 1;
        try {
            const factor = St.ThemeContext.get_for_stage(global.stage)?.scale_factor;
            if (typeof factor === 'number' && factor > 0)
                sf = factor;
        } catch (_e) {
            sf = 1;
        }

        set1f('u_size_x', Math.max(2, actor.width));
        set1f('u_size_y', Math.max(2, actor.height));
        set1f('u_radius', (this._params.radius ?? 18) * sf);
        set1f('u_pointer_x', this._pointerX);
        set1f('u_pointer_y', this._pointerY);
        set1f('u_hover', this._hover);
        set1f('u_press', this._press);
        set1f('u_specular', boostedSpecular);
        set1f('u_fresnel', this._params.fresnel ?? 0.85);
        set1f('u_angle', this._params.angle ?? 0);
        set1f('u_fringing', this._params.fringing ?? 0.10);
        set1f('u_tint_r', tint[0] ?? 1);
        set1f('u_tint_g', tint[1] ?? 1);
        set1f('u_tint_b', tint[2] ?? 1);
        set1f('u_tint_a', tint[3] ?? 0.22);
        set1f('u_edge_glow', this._params.edgeGlow ?? 0.38);

        set1f('u_sweep', this._sweepActive ? this._sweep : -0.4);
        set1f('u_sweep_width', this._params.sweepWidth ?? 0.28);
        set1f('u_shimmer_intensity', this._params.shimmerIntensity ?? 0.55);
        set1f('u_shimmer_mode', this._params.shimmerMode ?? 1);
        set1f('u_shim1_r', shim1[0] ?? 0.45);
        set1f('u_shim1_g', shim1[1] ?? 0.78);
        set1f('u_shim1_b', shim1[2] ?? 1.0);
        set1f('u_shim2_r', shim2[0] ?? 0.78);
        set1f('u_shim2_g', shim2[1] ?? 0.53);
        set1f('u_shim2_b', shim2[2] ?? 1.0);
    }

    vfunc_paint_node(node, paintContext, _flags) {
        const actor = this.get_actor();
        if (!actor || actor.width <= 0 || actor.height <= 0)
            return;

        node.add_child(new Clutter.ActorNode(actor, -1));

        if (!this._active || this._shaderUnsupported
            || (this._hover <= 0.002 && this._press <= 0.002 && !this._sweepActive))
            return;

        const framebuffer = paintContext?.get_framebuffer?.();
        const context = framebuffer?.get_context?.() ?? this._context;
        if (!context)
            return;

        const pipeline = this._ensurePipeline(context);
        if (!pipeline)
            return;

        this._uploadUniforms(actor);

        const opacity = Math.max(0, Math.min(1, actor.get_paint_opacity() / 255));
        SHARED_COLOR.init_from_4f(opacity, opacity, opacity, opacity);
        pipeline.set_color(SHARED_COLOR);

        const overlayNode = new Clutter.PipelineNode(pipeline);
        overlayNode.set_name('LgsLiquidLensOverlay');
        SHARED_BOX.init(0, 0, actor.width, actor.height);
        overlayNode.add_texture_rectangle(SHARED_BOX, 0, 0, 1, 1);
        node.add_child(overlayNode);
    }

    vfunc_set_actor(actor) {
        if (!actor)
            this._stopAnimLoop();
        super.vfunc_set_actor(actor);
    }

    destroy() {
        this._stopAnimLoop();
        this._active = false;
        this._pipeline = null;
        this._context = null;
    }
});
