import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {gioAsync} from '../providers/providerScope.js';

// Only a fixed sibling of the extension's own path, never supplied by a
// remote request or imported preferences. All filesystem probes are async.
export async function resolveBridgeHelper(extensionPath,cancellable){
    try{
        const info=await gioAsync(Gio.File.new_for_path(extensionPath),'query_info_async','query_info_finish',
            'standard::symlink-target',Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,GLib.PRIORITY_DEFAULT,cancellable);
        const target=info.get_symlink_target();
        const ext=target?(GLib.path_is_absolute(target)?target:GLib.build_filenamev([GLib.path_get_dirname(extensionPath),target])):extensionPath;
        const path=GLib.build_filenamev([GLib.path_get_dirname(ext),'integrations','native-host','grant_snapshot.py']);
        const helper=await gioAsync(Gio.File.new_for_path(path),'query_info_async','query_info_finish',
            'standard::type',Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,GLib.PRIORITY_DEFAULT,cancellable);
        return helper.get_file_type()===Gio.FileType.REGULAR?path:null;
    }catch{return null;}
}
