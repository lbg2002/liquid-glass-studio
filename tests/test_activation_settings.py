import os, sys
from pathlib import Path
os.environ['GSETTINGS_BACKEND']='memory'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import gi
gi.require_version('Gtk','4.0');gi.require_version('Adw','1')
from gi.repository import Gtk,Adw,Gio,GLib
from settings_bridge import SettingsBridge
from activation_settings import build_activation_group,read_rules,key_of,read_appearance,write_appearance,STYLE_KEY,DURATION_KEY
Gtk.init();Adw.init()
s=SettingsBridge().settings
assert key_of('org.example.App.desktop')=='org.example.app'
assert not key_of('bad=rule')
s.set_strv('island-activation-app-rules',['org.example.App=none','bad=unknown'])
assert read_rules(s)=={'org.example.app':'none'}
group=build_activation_group(s)
assert group.get_title()=='应用唤起与动画'
s.set_string('island-activation-style','liquid')
s.set_int('island-activation-duration-ms',300)
s.reset('island-activation-app-rules')
assert read_rules(s)=={}
write_appearance(s,STYLE_KEY,'org.example.app','fade')
write_appearance(s,DURATION_KEY,'org.example.app','180')
assert read_appearance(s,STYLE_KEY)=={'org.example.app':'fade'}
assert read_appearance(s,DURATION_KEY)=={'org.example.app':'180'}
write_appearance(s,STYLE_KEY,'org.example.app','default')
assert read_appearance(s,STYLE_KEY)=={}
print('ACTIVATION_SETTINGS_OK')

# Exercise the real window, not just the settings schema.
from unittest.mock import patch
import main
css = Gtk.CssProvider()
errors = []
css.connect('parsing-error', lambda _p, _s, err: errors.append(err.message))
css.load_from_string(main.APP_CSS)
assert not errors, errors
app = Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
with patch.object(main.LiquidGlassWindow, '_refresh_telemetry'), \
        patch.object(SettingsBridge, 'discover_local_apps', return_value=[]) as scan:
    win = main.LiquidGlassWindow(app)
    try:
        win.present()
        loop = GLib.MainLoop()
        GLib.timeout_add(300, loop.quit)
        loop.run()
        assert win.get_mapped()
        assert scan.call_count == 0
        win._preview_toggle.set_active(False)
        win._search.set_text('LocalSend')
        win._first_result()
        assert win._stack.get_visible_child_name() == 'hub'
        win._navigate_to('quickstart')
        assert not win._preview_toggle.get_active()
        win._search.set_text('过渡动画')
        win._first_result()
        assert win._stack.get_visible_child_name() == 'island' and win._found
        assert win._found is win._motion_row
        win._search.set_text('unlikely-absent-key-340')
        win._first_result()
        assert win._stack.get_visible_child_name() == 'island'
        win._navigate_to('notifications')
        assert scan.call_count == 1
        win._navigate_to('island')
        win._navigate_to('notifications')
        assert scan.call_count == 1
        win.bridge.settings.set_boolean('reduce-motion', True)
        win._refresh_all_ui()
        assert win._stack.get_transition_duration() == 0
        assert win._preview_revealer.get_transition_duration() == 0
        win._search.set_text('一键更新')
        win._first_result()
        assert win._stack.get_visible_child_name() == 'about'
        assert win._updates.button.get_label() == '检查更新'
        print('SETTINGS_NAVIGATION_OK')
    finally:
        win._on_close_request(win)
        win.destroy()
