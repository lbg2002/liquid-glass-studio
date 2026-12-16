import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {resolveDropHubScript} from '../extension/core/dropHubPath.js';
import {resolveBridgeHelper} from '../extension/island/bridge/helperPath.js';
// A missing optional attribute must not emit a GLib critical even if the
// lookup itself returns the expected null.
GLib.log_set_always_fatal(GLib.LogLevelFlags.LEVEL_ERROR|GLib.LogLevelFlags.LEVEL_CRITICAL);
const [source,missing]=ARGV;
const directory=Gio.File.new_for_uri(import.meta.url).get_parent().get_parent().get_child('extension').get_path();
const c=new Gio.Cancellable();
const a=await resolveBridgeHelper(source,c),b=await resolveBridgeHelper(missing,c);
if(!a?.endsWith('/integrations/native-host/grant_snapshot.py')||b!==null)throw Error('source/standalone helper resolution');
if(await resolveBridgeHelper(directory,c)!==a)throw Error('ordinary checkout helper resolution');
c.cancel();
if(await resolveBridgeHelper(source,c)!==null)throw Error('cancelled probe');
print('REVIEW_HELPER_OK');

// Same real GIO probes as the Hub launcher, under fatal criticals.
const root=Gio.File.new_for_path(missing).get_parent();
const relative=root.get_child('relative');
const checkout=root.get_child('checkout');
checkout.make_symbolic_link(Gio.File.new_for_path(directory).get_parent().get_path(),null);
relative.make_symbolic_link('checkout/extension',null);
const selected=[directory,source,relative.get_path()].map(path=>resolveDropHubScript(path,root.get_path()));
const expected=Gio.File.new_for_path(directory).get_parent().get_child('app').get_child('drop_hub.py').get_path();
if(selected[0]!==expected||selected[1]!==expected||!selected[2].endsWith('/checkout/app/drop_hub.py'))
    throw Error('Hub resolution for ordinary directory and absolute/relative installer links');
if(resolveDropHubScript(missing,root.get_path())!=='')throw Error('standalone Hub lookup must not consult actual home');
const bin=root.get_child('.local').get_child('bin');
bin.make_directory_with_parents(null);
const installed=bin.get_child('liquid-drop-hub');
installed.make_symbolic_link(expected,null);
if(resolveDropHubScript(missing,root.get_path())!==installed.get_path())throw Error('missing source must use installed fallback');
print('HUB_HELPER_PATH_OK');
