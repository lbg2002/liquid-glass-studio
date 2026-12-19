"""On-demand picker for one completed receipt, independent of island timeout."""
import json
from pathlib import Path
import sys

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gio, GLib, Gtk, Pango


def build_window(app, paths):
    window = Adw.ApplicationWindow(application=app, title='打开收到的文件')
    window.set_default_size(420, min(540, 148 + 52 * len(paths)))
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    header = Adw.HeaderBar()
    header.set_title_widget(Adw.WindowTitle(title='打开收到的文件', subtitle=f'本次接收 · {len(paths)} 项'))
    content.append(header)
    search = Gtk.SearchEntry(placeholder_text='按文件名筛选', margin_start=14, margin_end=14, margin_top=10)
    if len(paths) > 8:
        content.append(search)
    scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, margin_top=12, margin_bottom=12,
                       margin_start=14, margin_end=14, valign=Gtk.Align.START)
    rows.add_css_class('boxed-list')
    scroll.set_child(rows)
    content.append(scroll)
    overlay = Adw.ToastOverlay()
    overlay.set_child(content)
    window.set_content(overlay)
    for path in sorted(paths, key=lambda p: p.name.casefold()):
        row = Gtk.ListBoxRow(activatable=True)
        row.path = path
        box = Gtk.Box(spacing=12, margin_start=14, margin_end=14, margin_top=12, margin_bottom=12)
        mime = Gio.content_type_guess(path.name, None)[0]
        box.append(Gtk.Image(gicon=Gio.content_type_get_symbolic_icon(mime), pixel_size=22))
        box.append(Gtk.Label(label=path.name, xalign=0, hexpand=True, tooltip_text=path.name,
                             max_width_chars=34, ellipsize=Pango.EllipsizeMode.MIDDLE))
        box.append(Gtk.Image(icon_name='go-next-symbolic', css_classes=['dim-label']))
        row.set_child(box)
        rows.append(row)
    if len(paths) > 8:
        rows.set_filter_func(lambda row: search.get_text().casefold() in row.path.name.casefold())
        search.connect('search-changed', lambda *_: rows.invalidate_filter())

    def activate(_rows, row):
        try:
            path = row.path
            if not path.is_absolute() or not path.is_file() or path.resolve(strict=True) != path:
                raise ValueError('missing file')
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except (GLib.Error, OSError, ValueError, RuntimeError):
            overlay.add_toast(Adw.Toast(title='无法打开，请检查文件位置和默认应用'))
            return
        window.close()

    rows.connect('row-activated', activate)
    return window, rows


def main():
    files = json.load(sys.stdin)
    if not isinstance(files, list) or not 2 <= len(files) <= 512:
        return 1
    paths = [Path(f) for f in files]
    app = Adw.Application(application_id='io.github.lbg2002.LiquidTransfer.Picker',
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    def present(application):
        window, _ = build_window(application, paths)
        window.present()
    app.connect('activate', present)
    return app.run([])


if __name__ == '__main__':
    raise SystemExit(main())
