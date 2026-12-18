// Native determinate progress views. A value update only scales one existing actor.
import Clutter from 'gi://Clutter';
import Pango from 'gi://Pango';
import St from 'gi://St';

const wrappedGeometry = new WeakMap();

// Horizontal St containers may allocate only an unconstrained single line.
// Use the already themed Pango layout at the computed content width. Do not
// mutate the live layout or resize an actor when its allocation is unchanged.
export function fitManagedText(label, width, maximum = Infinity) {
    const text = label?.clutter_text;
    if (!text?.line_wrap || !label.visible) return;
    width = Math.max(1, Math.floor(width));
    label.ensure_style?.();
    const font = text.font_name;
    const previous = wrappedGeometry.get(label);
    if (previous && previous.width === width && previous.text === label.text &&
        previous.font === font && previous.maximum === maximum) return;
    const layout = text.get_layout().copy();
    layout.set_wrap(Pango.WrapMode.WORD_CHAR);
    layout.set_ellipsize(Pango.EllipsizeMode.NONE);
    layout.set_width(width * Pango.SCALE);
    layout.set_height(-1);
    const [, measured] = layout.get_pixel_size();
    const height = Math.min(Math.ceil(measured), maximum);
    if (height !== previous?.height) label.set_height(height);
    wrappedGeometry.set(label, {width, text: label.text, font, maximum, height});
}

function track(className) {
    const fill = new St.Widget({style_class: 'ls-agent-track-fill', x_expand: true, y_expand: true});
    const rail = new St.Bin({style_class: className, x_expand: true, child: fill, clip_to_allocation: true});
    fill.set_pivot_point(0, 0.5);
    let previousAccent;
    return {rail, update(value, accent) {
        if (fill.scale_x !== value)
            fill.scale_x = value;
        if (previousAccent !== accent) {
            previousAccent = accent;
            fill.set_style(/^#[\da-f]{6}$/i.test(accent || '') ? 'background-color: ' + accent + ';' : '');
        }
    }};
}

function text(className, expand = false) {
    const item = new St.Label({style_class: className, x_expand: expand, y_align: Clutter.ActorAlign.CENTER});
    item.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    return item;
}

function write(actor, value) {
    if (actor.text !== value)
        actor.text = value;
}

function percent(value) {
    // Rounding must not report a completed job while the last step is running.
    return (value === 1 ? 100 : Math.min(99, Math.round(value * 100))) + '%';
}

export function buildPillMeter() {
    const box = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL,
        style_class: 'ls-agent-pill-meter', y_align: Clutter.ActorAlign.CENTER, visible: false});
    const label = text('ls-agent-pill-percent');
    label.x_align = Clutter.ActorAlign.CENTER;
    const bar = track('ls-agent-pill-track');
    box.add_child(label);
    box.add_child(bar.rail);
    return {box, update(value, accent) {
        box.visible = value !== null;
        if (box.visible) {
            write(label, percent(value));
            bar.update(value, accent);
        }
    }};
}

export function buildProgressCard(onClose) {
    const box = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL,
        style_class: 'ls-agent-progress-card-body', x_expand: true,
        x_align: Clutter.ActorAlign.FILL, y_align: Clutter.ActorAlign.CENTER});
    const heading = new St.BoxLayout({style_class: 'ls-agent-progress-line'});
    const title = text('ls-agent-progress-heading', true);
    const close = new St.Button({style_class: 'ls-agent-progress-close',
        child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 13}),
        accessible_name: '关闭进度卡', reactive: true, can_focus: true, y_align: Clutter.ActorAlign.CENTER});
    close.connect('clicked', onClose);
    heading.add_child(title);
    heading.add_child(close);
    box.add_child(heading);
    const body = text('ls-agent-progress-note', true);
    body.clutter_text.line_wrap = true;
    body.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
    body.clutter_text.single_line_mode = false;
    body.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    // Keep the title/close affordance and the meter pinned if a detailed note scrolls.
    const noteContent = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true});
    noteContent.add_child(body);
    const noteScroll = new St.ScrollView({
        hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC,
        overlay_scrollbars: true, x_expand: true, visible: false,
    });
    noteScroll.set_child(noteContent);
    box.add_child(noteScroll);
    const line = new St.BoxLayout({style_class: 'ls-agent-progress-line'});
    const stage = text('ls-agent-progress-stage', true);
    const pct = text('ls-agent-progress-percent');
    line.add_child(stage);
    line.add_child(pct);
    box.add_child(line);
    const bar = track('ls-agent-card-track');
    box.add_child(bar.rail);
    return {box, limitNote(maxHeight, noteWidth) {
        const css = 'max-height: ' + maxHeight + 'px;';
        if (noteScroll.get_style() !== css) noteScroll.set_style(css);
        if (noteScroll.visible) fitManagedText(body, noteWidth);
    }, update(activity, value, accent) {
        const label = activity.agentComponents[0].label || '进度';
        write(title, activity.title);
        write(stage, label);
        write(pct, percent(value));
        const note = activity.subtitle || activity.body || '';
        noteScroll.visible = Boolean(note && note !== activity.title && note !== label);
        if (noteScroll.visible)
            write(body, note);
        close.visible = Boolean(activity.canDismiss);
        bar.update(value, accent);
    }};
}
