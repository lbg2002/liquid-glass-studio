import os, sys
from pathlib import Path
os.environ['GSETTINGS_BACKEND']='memory'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import gi
gi.require_version('Gtk','4.0');gi.require_version('Adw','1')
from gi.repository import Gtk,Adw
from settings_bridge import SettingsBridge
from activation_settings import build_activation_group,read_rules,key_of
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
print('ACTIVATION_SETTINGS_OK')
