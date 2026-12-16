import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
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
