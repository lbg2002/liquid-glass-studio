import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import GObject from 'gi://GObject';
import St from 'gi://St';

const SHARED_BOX = new Clutter.ActorBox();

let stageTrackerRefs = 0;
let paintedView = null;
let beforePaintSigId = 0;
let afterPaintSigId = 0;

function acquireStageTracker() {
    stageTrackerRefs++;
    if (stageTrackerRefs === 1 && global.stage) {
        beforePaintSigId = global.stage.connect('before-paint', (_stage, view) => {
            paintedView = view || null;
        });
        afterPaintSigId = global.stage.connect('after-paint', () => {
            paintedView = null;
        });
    }
}

function releaseStageTracker() {
    stageTrackerRefs = Math.max(0, stageTrackerRefs - 1);
    if (stageTrackerRefs === 0) {
        if (beforePaintSigId && global.stage) {
            try {
                global.stage.disconnect(beforePaintSigId);
            } catch (_e) {
                // ignore
            }
        }
        if (afterPaintSigId && global.stage) {
            try {
                global.stage.disconnect(afterPaintSigId);
            } catch (_e) {
                // ignore
            }
        }
        beforePaintSigId = 0;
        afterPaintSigId = 0;
        paintedView = null;
    }
}

// Mutter 48+ moved Cogl.blit_framebuffer to Cogl.Framebuffer.prototype.blit
const blitFramebuffer = Cogl.Framebuffer.prototype?.blit
    ? (src, dst, sx, sy, dx, dy, w, h) => src.blit(dst, sx, sy, dx, dy, w, h)
    : (src, dst, sx, sy, dx, dy, w, h) => Cogl.blit_framebuffer(src, dst, sx, sy, dx, dy, w, h);

const PIXEL_EPSILON = 1 / 1024;

function geometryFromCorners(corners, framebuffer) {
    if (!corners.flat().every(Number.isFinite))
        return null;

    const fbW = framebuffer.get_width();
    const fbH = framebuffer.get_height();
    if (fbW <= 0 || fbH <= 0)
        return null;

    const xs = corners.map(p => p[0]);
    const ys = corners.map(p => p[1]);
    const sourceX = Math.floor(Math.min(...xs) + PIXEL_EPSILON);
    const sourceY = Math.floor(Math.min(...ys) + PIXEL_EPSILON);
    const width = Math.max(1, Math.ceil(Math.max(...xs) - PIXEL_EPSILON) - sourceX);
    const height = Math.max(1, Math.ceil(Math.max(...ys) - PIXEL_EPSILON) - sourceY);

    const clippedSourceX = Math.max(0, sourceX);
    const clippedSourceY = Math.max(0, sourceY);
    const destinationX = clippedSourceX - sourceX;
    const destinationY = clippedSourceY - sourceY;
    const copyWidth = Math.max(0, Math.min(width - destinationX, fbW - clippedSourceX));
    const copyHeight = Math.max(0, Math.min(height - destinationY, fbH - clippedSourceY));
    if (copyWidth <= 0 || copyHeight <= 0)
        return null;

    return {
        sourceX: clippedSourceX,
        sourceY: clippedSourceY,
        destinationX,
        destinationY,
        copyWidth,
        copyHeight,
        width,
        height,
    };
}

function captureGeometry(actor, framebuffer) {
    const m = framebuffer.get_modelview_matrix()
        .multiply(framebuffer.get_projection_matrix())
        .to_float();
    const vx = framebuffer.get_viewport_x();
    const vy = framebuffer.get_viewport_y();
    const vw = framebuffer.get_viewport_width();
    const vh = framebuffer.get_viewport_height();
    const corners = [[0, 0], [actor.width, 0], [0, actor.height], [actor.width, actor.height]]
        .map(([x, y]) => {
            const w = x * m[3] + y * m[7] + m[15];
            if (!Number.isFinite(w) || Math.abs(w) < 1e-6)
                return [NaN, NaN];
            return [
                vx + ((x * m[0] + y * m[4] + m[12]) / w + 1) * vw * 0.5,
                vy + (1 - (x * m[1] + y * m[5] + m[13]) / w) * vh * 0.5,
            ];
        });
    return geometryFromCorners(corners, framebuffer);
}

function viewCaptureGeometry(actor, view) {
    const layout = view.layout;
    const scale = view.get_scale();
    const corners = actor.get_abs_allocation_vertices()
        .map(v => [(v.x - layout.x) * scale, (v.y - layout.y) * scale]);
    return geometryFromCorners(corners, view.get_framebuffer());
}

const BLUR_DECLARATIONS = `
uniform float u_step_x;
uniform float u_step_y;
uniform float u_uv_min_x;
uniform float u_uv_min_y;
uniform float u_uv_max_x;
uniform float u_uv_max_y;

vec4 lgs_sample_clamped(vec2 uv) {
    vec2 clamped = clamp(uv, vec2(u_uv_min_x, u_uv_min_y), vec2(u_uv_max_x, u_uv_max_y));
    return texture2D(cogl_sampler0, clamped);
}

vec4 lgs_blur_pass() {
    vec2 uv = cogl_tex_coord_in[0].st;
    vec2 step_uv = vec2(u_step_x, u_step_y);
    vec4 sum = lgs_sample_clamped(uv) * 0.227027;
    sum += lgs_sample_clamped(uv + step_uv * 1.384615) * 0.316216;
    sum += lgs_sample_clamped(uv - step_uv * 1.384615) * 0.316216;
    sum += lgs_sample_clamped(uv + step_uv * 3.230769) * 0.070270;
    sum += lgs_sample_clamped(uv - step_uv * 3.230769) * 0.070270;
    return sum;
}
`;

const GLASS_DECLARATIONS = `
uniform float u_size_x;
uniform float u_size_y;
uniform float u_radius;
uniform float u_tex_u;
uniform float u_tex_v;
uniform float u_opacity;

uniform float u_strength;
uniform float u_bezel;
uniform float u_thickness;
uniform float u_rim_spread;
uniform float u_snell_curve;
uniform float u_reach;
uniform float u_fringing;
uniform float u_fresnel;
uniform float u_angle;
uniform float u_fresnel_width;
uniform float u_specular;
uniform float u_edge_border;
uniform float u_edge_glow;
uniform float u_tint_r;
uniform float u_tint_g;
uniform float u_tint_b;
uniform float u_tint_a;
uniform float u_frost_noise;

float lgs_sd_rounded_box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - r;
}

float lgs_convex_squircle(float x) {
    return pow(1.0 - pow(1.0 - clamp(x, 0.0, 1.0), 4.0), 0.25);
}

vec2 lgs_snell_ray(vec2 normal, float eta) {
    float cos_i = -normal.y;
    float k = 1.0 - eta * eta * (1.0 - cos_i * cos_i);
    if (k < 0.0)
        return vec2(0.0);
    float sq = sqrt(k);
    return vec2(-(eta * cos_i + sq) * normal.x, eta - (eta * cos_i + sq) * normal.y);
}

float lgs_snell_raw(float br, float gt, float bw, float eta) {
    float x = clamp(br, 0.05, 0.95);
    float y = lgs_convex_squircle(x);
    float y2 = lgs_convex_squircle(x + 0.001);
    float d = (y2 - y) / 0.001;
    float m = sqrt(d * d + 1.0);
    vec2 n = vec2(-d / m, -1.0 / m);
    vec2 r = lgs_snell_ray(n, eta);
    if (length(r) < 0.0001 || abs(r.y) < 0.0001)
        return 0.0;
    return r.x * (y * bw + gt) / r.y;
}

float lgs_snell_disp(float br, float gt, float bw, float eta) {
    float peak = lgs_snell_raw(0.05, gt, bw, eta);
    if (abs(peak) < 0.0001)
        return 0.0;
    float raw = lgs_snell_raw(br, gt, bw, eta);
    return (raw / peak) * (1.0 - smoothstep(0.0, 1.0, br));
}

float lgs_edge_profile(float dist_from_edge, float ref_height) {
    float t = clamp(dist_from_edge / max(ref_height, 0.001), 0.0, 1.0);
    return 1.0 - sqrt(t * (2.0 - t));
}

float lgs_luminance(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

float lgs_hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec3 lgs_sample_unpremul(vec2 uv) {
    vec2 pad = vec2(1.0 / max(u_size_x, 4.0), 1.0 / max(u_size_y, 4.0)) * vec2(u_tex_u, u_tex_v);
    vec2 max_uv = max(pad, vec2(u_tex_u, u_tex_v) - pad);
    vec2 safe_uv = clamp(uv * vec2(u_tex_u, u_tex_v), pad, max_uv);
    vec4 s = texture2D(cogl_sampler0, safe_uv);
    return s.a > 0.0001 ? clamp(s.rgb / s.a, 0.0, 1.0) : vec3(0.0);
}

vec4 lgs_backdrop_glass() {
    vec2 size = vec2(max(2.0, u_size_x), max(2.0, u_size_y));
    vec2 half_size = size * 0.5;
    float shortest = min(size.x, size.y);
    float radius = clamp(u_radius, 2.0, shortest * 0.5);
    vec2 uv = cogl_tex_coord_in[0].st;
    vec2 pos = uv * size;
    vec2 centered = pos - half_size;

    float dist = lgs_sd_rounded_box(centered, half_size, radius);
    float inside = 1.0 - smoothstep(-0.75, 0.75, dist);
    if (inside <= 0.001)
        return vec4(0.0);

    float edge_dist = max(0.0, -dist);
    vec2 q = abs(centered) - half_size + vec2(radius);
    vec2 grad = length(max(q, vec2(0.0))) > 0.0001
        ? normalize(max(q, vec2(0.0))) * sign(centered)
        : (q.x > q.y ? vec2(sign(centered.x), 0.0) : vec2(0.0, sign(centered.y)));

    float bezel = max(2.0, min(u_bezel, shortest * 0.5));
    float rim_band_w = min(max(2.0, bezel * 0.35 * max(1.0, u_rim_spread)), max(2.0, radius));
    float lens_band = max(rim_band_w, min(u_reach, shortest * 0.48));
    float glass_thick = max(1.0, bezel * 0.55 * u_thickness) * (lens_band / max(rim_band_w, 1.0));

    vec3 refracted;
    if (edge_dist < lens_band && u_strength > 0.001) {
        float edge_band = clamp(1.0 - edge_dist / lens_band, 0.0, 1.0);
        float norm_disp = pow(max(lgs_edge_profile(edge_dist, glass_thick), 0.0), 0.7);
        if (u_snell_curve > 0.001) {
            float br = clamp(edge_dist / max(lens_band, 0.001), 0.0, 1.0);
            float snell = lgs_snell_disp(br, max(1.0, glass_thick), max(1.0, lens_band), 1.0 / 1.5);
            norm_disp = mix(norm_disp, snell, clamp(u_snell_curve, 0.0, 1.0));
        }
        vec2 disp_uv = (-grad * norm_disp * lens_band * u_strength * edge_band * 1.35) / size;
        float disp = clamp(u_fringing, 0.0, 1.0) * 0.85;
        if (disp > 0.002) {
            vec2 ca = disp_uv * clamp(norm_disp, 0.0, 1.0) * disp;
            float r = lgs_sample_unpremul(uv + disp_uv + ca).r;
            float g = lgs_sample_unpremul(uv + disp_uv).g;
            float b = lgs_sample_unpremul(uv + disp_uv - ca).b;
            refracted = vec3(r, g, b);
        } else {
            refracted = lgs_sample_unpremul(uv + disp_uv);
        }
        if (u_edge_glow > 0.001 && edge_dist < rim_band_w * 0.65) {
            float g_band = 1.0 - smoothstep(0.0, max(1.5, rim_band_w * 0.65), edge_dist);
            vec3 glow_c = lgs_sample_unpremul(uv - grad * (rim_band_w * 0.15) / size);
            refracted = mix(refracted, clamp(glow_c * 1.15, 0.0, 1.0), g_band * g_band * u_edge_glow * 0.55);
        }
    } else {
        refracted = lgs_sample_unpremul(uv);
    }

    // Subtle vibrancy saturation boost before frosting tint
    float luma = lgs_luminance(refracted);
    vec3 vibrant = clamp(mix(vec3(luma), refracted, 1.12), 0.0, 1.0);

    vec3 tint_rgb = vec3(u_tint_r, u_tint_g, u_tint_b);
    vec3 out_rgb = mix(vibrant, tint_rgb, clamp(u_tint_a, 0.0, 0.92));

    if (u_frost_noise > 0.001) {
        float grain = (lgs_hash12(pos) - 0.5) * u_frost_noise * 0.16;
        out_rgb = clamp(out_rgb + vec3(grain), 0.0, 1.0);
    }

    // Directional two-sided Fresnel rim glare + specular bevel
    float rad = u_angle * 0.0174532925;
    vec2 light_dir = vec2(sin(rad), -cos(rad));
    float dir_dot = dot(grad, light_dir);
    float facing = abs(dir_dot);
    float fw = clamp(u_fresnel_width, 0.5, 5.0);
    float ring_w = clamp(rim_band_w * 0.22 * fw, 1.0, 2.4 * fw);
    float ring = clamp(edge_dist + 0.5, 0.0, 1.0) *
                 clamp(ring_w - edge_dist + 0.5, 0.0, 1.0) *
                 (1.0 - clamp(edge_dist / ring_w, 0.0, 1.0));

    float fresnel_term = ring * (0.28 + 0.72 * pow(facing, 1.35)) * u_fresnel;
    fresnel_term *= mix(0.40, 1.0, lgs_luminance(out_rgb));
    fresnel_term = min(fresnel_term, 0.34);
    out_rgb = 1.0 - (1.0 - out_rgb) * (1.0 - fresnel_term);

    if (u_specular > 0.001) {
        float side = dir_dot < 0.0 ? 1.0 : 0.6;
        float spec_bloom = exp(-edge_dist / max(1.5, rim_band_w * 0.25)) * 0.28;
        float spec = clamp((ring * 0.85 + spec_bloom) * facing * side * u_specular, 0.0, 0.55);
        out_rgb = 1.0 - (1.0 - out_rgb) * (1.0 - spec);
    }

    if (u_edge_border > 0.001) {
        float border_line = 1.0 - smoothstep(0.6, 1.6, edge_dist);
        float side_mask = 1.0 - smoothstep(0.25, 0.85, facing);
        out_rgb *= 1.0 - u_edge_border * 0.24 * border_line * side_mask;
    }

    float a = clamp(inside * u_opacity, 0.0, 1.0);
    return vec4(clamp(out_rgb, 0.0, 1.0) * a, a);
}
`;

let sharedBlurSnippet = null;
let sharedGlassSnippet = null;

function getBlurSnippet() {
    if (!sharedBlurSnippet) {
        sharedBlurSnippet = Cogl.Snippet.new(
            Cogl.SnippetHook.FRAGMENT,
            BLUR_DECLARATIONS,
            null,
        );
        sharedBlurSnippet.set_replace('cogl_color_out = lgs_blur_pass();');
    }
    return sharedBlurSnippet;
}

function getGlassSnippet() {
    if (!sharedGlassSnippet) {
        sharedGlassSnippet = Cogl.Snippet.new(
            Cogl.SnippetHook.FRAGMENT,
            GLASS_DECLARATIONS,
            null,
        );
        sharedGlassSnippet.set_replace(
            'vec4 _lgs_glass_out = lgs_backdrop_glass();\n' +
            'if (_lgs_glass_out.a <= 0.001) discard;\n' +
            'cogl_color_out = _lgs_glass_out;',
        );
    }
    return sharedGlassSnippet;
}

function setUniform1f(pipeline, locs, name, value) {
    const loc = locs[name];
    if (loc !== undefined && loc >= 0)
        pipeline.set_uniform_1f(loc, value);
}

function nextCapacity(needed, current) {
    if (current >= needed && current <= needed * 2)
        return current;
    return Math.max(64, Math.ceil(needed * 1.25));
}

export const LiquidBackdropGlassEffect = GObject.registerClass({
    GTypeName: 'LgsLiquidBackdropGlassEffect',
}, class LiquidBackdropGlassEffect extends Clutter.Effect {
    _init(params = {}, onUnsupported = null) {
        super._init();
        this._onUnsupported = onUnsupported;
        this._unsupported = false;
        this._trackingStage = false;
        this._context = null;

        this._captureTarget = null;
        this._blurHTarget = null;
        this._blurVTarget = null;
        this._blurHPipeline = null;
        this._blurHLocs = null;
        this._blurVPipeline = null;
        this._blurVLocs = null;
        this._glassPipeline = null;
        this._glassLocs = null;

        this._params = {
            radius: 24,
            blurRadius: 18,
            strength: 0.92,
            bezel: 30,
            thickness: 1.5,
            rimSpread: 4.4,
            snellCurve: 0.60,
            reach: 18,
            fringing: 0.08,
            fresnel: 0.88,
            angle: -15,
            fresnelWidth: 2.1,
            specular: 0.45,
            edgeBorder: 0.45,
            edgeGlow: 0.45,
            tint: [0.10, 0.13, 0.19, 0.52],
            frostNoise: 0.0,
            ...params,
        };
    }

    get isUnsupported() {
        return this._unsupported;
    }

    updateParams(params) {
        if (!params)
            return;
        Object.assign(this._params, params);
        this.queue_repaint();
    }

    _createOffscreenTarget(context, width, height) {
        const tex = Cogl.Texture2D.new_with_size(context, width, height);
        tex.set_components(Cogl.TextureComponents.RGBA);
        tex.allocate();

        const fb = Cogl.Offscreen.new_with_texture(tex);
        fb.allocate();
        fb.clear4f(Cogl.BufferBit.COLOR, 0, 0, 0, 0);

        return { texture: tex, framebuffer: fb, width, height };
    }

    _ensureTarget(current, context, neededW, neededH) {
        if (current && current.width >= neededW && current.height >= neededH &&
            current.width <= neededW * 2 && current.height <= neededH * 2) {
            return current;
        }
        const capW = nextCapacity(neededW, current?.width ?? 0);
        const capH = nextCapacity(neededH, current?.height ?? 0);
        return this._createOffscreenTarget(context, capW, capH);
    }

    _createBlurPipeline(context, texture) {
        const pipeline = Cogl.Pipeline.new(context);
        pipeline.set_layer_texture(0, texture);
        pipeline.set_layer_filters(0, Cogl.PipelineFilter.LINEAR, Cogl.PipelineFilter.LINEAR);
        pipeline.set_layer_wrap_mode(0, Cogl.PipelineWrapMode.CLAMP_TO_EDGE);
        pipeline.set_blend('RGBA = ADD(SRC_COLOR, 0)');
        pipeline.add_snippet(getBlurSnippet());
        const names = [
            'u_step_x', 'u_step_y',
            'u_uv_min_x', 'u_uv_min_y', 'u_uv_max_x', 'u_uv_max_y',
        ];
        const locs = {};
        for (const name of names)
            locs[name] = pipeline.get_uniform_location(name);
        return { pipeline, locs };
    }

    _createGlassPipeline(context, texture) {
        const pipeline = Cogl.Pipeline.new(context);
        pipeline.set_layer_texture(0, texture);
        pipeline.set_layer_filters(0, Cogl.PipelineFilter.LINEAR, Cogl.PipelineFilter.LINEAR);
        pipeline.set_layer_wrap_mode(0, Cogl.PipelineWrapMode.CLAMP_TO_EDGE);
        pipeline.set_blend('RGBA = ADD(SRC_COLOR, DST_COLOR*(1-SRC_COLOR[A]))');
        pipeline.add_snippet(getGlassSnippet());
        const names = [
            'u_size_x', 'u_size_y', 'u_radius', 'u_tex_u', 'u_tex_v', 'u_opacity',
            'u_strength', 'u_bezel', 'u_thickness', 'u_rim_spread', 'u_snell_curve',
            'u_reach', 'u_fringing', 'u_fresnel', 'u_angle', 'u_fresnel_width',
            'u_specular', 'u_edge_border', 'u_edge_glow',
            'u_tint_r', 'u_tint_g', 'u_tint_b', 'u_tint_a', 'u_frost_noise',
        ];
        const locs = {};
        for (const name of names)
            locs[name] = pipeline.get_uniform_location(name);
        return { pipeline, locs };
    }

    _ensureGpuResources(context, capW, capH, blurW, blurH) {
        if (this._context !== context) {
            this._releaseGpuResources();
            this._context = context;
        }

        const prevCap = this._captureTarget;
        const prevBlurH = this._blurHTarget;
        const prevBlurV = this._blurVTarget;

        this._captureTarget = this._ensureTarget(prevCap, context, capW, capH);
        this._blurHTarget = this._ensureTarget(prevBlurH, context, blurW, blurH);
        this._blurVTarget = this._ensureTarget(prevBlurV, context, blurW, blurH);

        if (!this._blurHPipeline || this._captureTarget !== prevCap) {
            const created = this._createBlurPipeline(context, this._captureTarget.texture);
            this._blurHPipeline = created.pipeline;
            this._blurHLocs = created.locs;
        }
        if (!this._blurVPipeline || this._blurHTarget !== prevBlurH) {
            const created = this._createBlurPipeline(context, this._blurHTarget.texture);
            this._blurVPipeline = created.pipeline;
            this._blurVLocs = created.locs;
        }
        if (!this._glassPipeline || this._blurVTarget !== prevBlurV) {
            const created = this._createGlassPipeline(context, this._blurVTarget.texture);
            this._glassPipeline = created.pipeline;
            this._glassLocs = created.locs;
        }
    }

    _releaseGpuResources() {
        this._captureTarget = null;
        this._blurHTarget = null;
        this._blurVTarget = null;
        this._blurHPipeline = null;
        this._blurHLocs = null;
        this._blurVPipeline = null;
        this._blurVLocs = null;
        this._glassPipeline = null;
        this._glassLocs = null;
        this._context = null;
    }

    _getScaleFactor() {
        try {
            const factor = St.ThemeContext.get_for_stage(global.stage)?.scale_factor;
            return (typeof factor === 'number' && factor > 0) ? factor : 1;
        } catch (_e) {
            return 1;
        }
    }

    _uploadGlassUniforms(actor, opacity, texU, texV) {
        const p = this._glassPipeline;
        const l = this._glassLocs;
        if (!p || !l)
            return;

        const cfg = this._params;
        const sf = this._getScaleFactor();
        const tint = cfg.tint || [0.10, 0.13, 0.19, 0.52];
        setUniform1f(p, l, 'u_size_x', Math.max(2, actor.width));
        setUniform1f(p, l, 'u_size_y', Math.max(2, actor.height));
        setUniform1f(p, l, 'u_radius', (cfg.radius ?? 24) * sf);
        setUniform1f(p, l, 'u_tex_u', texU);
        setUniform1f(p, l, 'u_tex_v', texV);
        setUniform1f(p, l, 'u_opacity', opacity);

        setUniform1f(p, l, 'u_strength', cfg.strength ?? 0.92);
        setUniform1f(p, l, 'u_bezel', (cfg.bezel ?? 30) * sf);
        setUniform1f(p, l, 'u_thickness', cfg.thickness ?? 1.5);
        setUniform1f(p, l, 'u_rim_spread', cfg.rimSpread ?? 4.4);
        setUniform1f(p, l, 'u_snell_curve', cfg.snellCurve ?? 0.60);
        setUniform1f(p, l, 'u_reach', (cfg.reach ?? 18) * sf);
        setUniform1f(p, l, 'u_fringing', cfg.fringing ?? 0.08);
        setUniform1f(p, l, 'u_fresnel', cfg.fresnel ?? 0.88);
        setUniform1f(p, l, 'u_angle', cfg.angle ?? -15);
        setUniform1f(p, l, 'u_fresnel_width', cfg.fresnelWidth ?? 2.1);
        setUniform1f(p, l, 'u_specular', cfg.specular ?? 0.45);
        setUniform1f(p, l, 'u_edge_border', cfg.edgeBorder ?? 0.45);
        setUniform1f(p, l, 'u_edge_glow', cfg.edgeGlow ?? 0.45);
        setUniform1f(p, l, 'u_tint_r', tint[0] ?? 0.10);
        setUniform1f(p, l, 'u_tint_g', tint[1] ?? 0.13);
        setUniform1f(p, l, 'u_tint_b', tint[2] ?? 0.19);
        setUniform1f(p, l, 'u_tint_a', tint[3] ?? 0.52);
        setUniform1f(p, l, 'u_frost_noise', cfg.frostNoise ?? 0.0);
    }

    _markUnsupported() {
        this._unsupported = true;
        this._releaseGpuResources();
        if (this._trackingStage) {
            releaseStageTracker();
            this._trackingStage = false;
        }
        try {
            this._onUnsupported?.();
        } catch (_e) {
            // ignore callback errors
        }
    }

    vfunc_paint_node(node, paintContext, _flags) {
        const actor = this.get_actor();
        if (!actor || actor.width < 2 || actor.height < 2)
            return;

        if (this._unsupported) {
            node.add_child(new Clutter.ActorNode(actor, -1));
            return;
        }

        const opacity = Math.max(0, Math.min(1, actor.get_paint_opacity() / 255));
        if (opacity <= 0.002) {
            node.add_child(new Clutter.ActorNode(actor, -1));
            return;
        }

        let sourceFb = paintContext?.get_framebuffer?.() ?? null;
        if (!sourceFb) {
            node.add_child(new Clutter.ActorNode(actor, -1));
            return;
        }

        const view = paintedView;
        let geometry = null;
        if (view && view.get_framebuffer?.() !== sourceFb) {
            sourceFb = view.get_framebuffer();
            geometry = sourceFb ? viewCaptureGeometry(actor, view) : null;
        } else {
            geometry = captureGeometry(actor, sourceFb);
        }

        const context = sourceFb?.get_context?.() ?? null;
        if (!geometry || !context) {
            node.add_child(new Clutter.ActorNode(actor, -1));
            return;
        }

        try {
            const capW = Math.max(2, geometry.width);
            const capH = Math.max(2, geometry.height);
            const blurW = Math.max(2, Math.ceil(capW * 0.5));
            const blurH = Math.max(2, Math.ceil(capH * 0.5));

            this._ensureGpuResources(context, capW, capH, blurW, blurH);

            const cap = this._captureTarget;
            if (geometry.destinationX > 0 || geometry.destinationY > 0 ||
                geometry.copyWidth < capW || geometry.copyHeight < capH) {
                cap.framebuffer.clear4f(Cogl.BufferBit.COLOR, 0, 0, 0, 0);
            }
            blitFramebuffer(
                sourceFb,
                cap.framebuffer,
                geometry.sourceX,
                geometry.sourceY,
                geometry.destinationX,
                geometry.destinationY,
                geometry.copyWidth,
                geometry.copyHeight,
            );

            const blurScale = Math.max(0.25, Math.min(3.5, (Number(this._params.blurRadius) || 18) / 8));
            const capU = capW / cap.width;
            const capV = capH / cap.height;

            // Pass 1: horizontal 9-tap Gaussian blur into half-res _blurHTarget
            const hTarget = this._blurHTarget;
            const hU = blurW / hTarget.width;
            const hV = blurH / hTarget.height;
            setUniform1f(this._blurHPipeline, this._blurHLocs, 'u_step_x', (blurScale / cap.width));
            setUniform1f(this._blurHPipeline, this._blurHLocs, 'u_step_y', 0.0);
            setUniform1f(this._blurHPipeline, this._blurHLocs, 'u_uv_min_x', 0.5 / cap.width);
            setUniform1f(this._blurHPipeline, this._blurHLocs, 'u_uv_min_y', 0.5 / cap.height);
            setUniform1f(this._blurHPipeline, this._blurHLocs, 'u_uv_max_x', Math.max(0.5 / cap.width, capU - 0.5 / cap.width));
            setUniform1f(this._blurHPipeline, this._blurHLocs, 'u_uv_max_y', Math.max(0.5 / cap.height, capV - 0.5 / cap.height));
            hTarget.framebuffer.set_viewport(0, 0, blurW, blurH);
            hTarget.framebuffer.orthographic(0, 0, blurW, blurH, -1, 1);
            hTarget.framebuffer.draw_textured_rectangle(this._blurHPipeline, 0, 0, blurW, blurH, 0, 0, capU, capV);

            // Pass 2: vertical 9-tap Gaussian blur into half-res _blurVTarget
            const vTarget = this._blurVTarget;
            const vU = blurW / vTarget.width;
            const vV = blurH / vTarget.height;
            setUniform1f(this._blurVPipeline, this._blurVLocs, 'u_step_x', 0.0);
            setUniform1f(this._blurVPipeline, this._blurVLocs, 'u_step_y', (blurScale / hTarget.height));
            setUniform1f(this._blurVPipeline, this._blurVLocs, 'u_uv_min_x', 0.5 / hTarget.width);
            setUniform1f(this._blurVPipeline, this._blurVLocs, 'u_uv_min_y', 0.5 / hTarget.height);
            setUniform1f(this._blurVPipeline, this._blurVLocs, 'u_uv_max_x', Math.max(0.5 / hTarget.width, hU - 0.5 / hTarget.width));
            setUniform1f(this._blurVPipeline, this._blurVLocs, 'u_uv_max_y', Math.max(0.5 / hTarget.height, hV - 0.5 / hTarget.height));
            vTarget.framebuffer.set_viewport(0, 0, blurW, blurH);
            vTarget.framebuffer.orthographic(0, 0, blurW, blurH, -1, 1);
            vTarget.framebuffer.draw_textured_rectangle(this._blurVPipeline, 0, 0, blurW, blurH, 0, 0, hU, hV);

            // Final pass: optical refraction, tint, and Fresnel rim drawn into stage paint node
            this._uploadGlassUniforms(actor, opacity, vU, vV);
            const glassNode = new Clutter.PipelineNode(this._glassPipeline);
            glassNode.set_name('LgsLiquidBackdropGlass');
            SHARED_BOX.init(0, 0, actor.width, actor.height);
            glassNode.add_texture_rectangle(SHARED_BOX, 0, 0, 1, 1);
            node.add_child(glassNode);
        } catch (_err) {
            this._markUnsupported();
        }

        node.add_child(new Clutter.ActorNode(actor, -1));
    }

    vfunc_set_actor(actor) {
        if (actor && !this._unsupported && !this._trackingStage) {
            acquireStageTracker();
            this._trackingStage = true;
        } else if (!actor) {
            this._releaseGpuResources();
            if (this._trackingStage) {
                releaseStageTracker();
                this._trackingStage = false;
            }
        }
        super.vfunc_set_actor(actor);
    }

    destroy() {
        this._onUnsupported = null;
        this._releaseGpuResources();
        if (this._trackingStage) {
            releaseStageTracker();
            this._trackingStage = false;
        }
    }
});
