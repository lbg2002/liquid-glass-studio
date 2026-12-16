import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

// Resolve the checkout installer's symlink or a sibling of a real extension
// directory. A regular directory has no symlink-target attribute in GIO.
export function resolveDropHubScript(extensionPath, homeDir = GLib.get_home_dir()) {
    const candidates = [];
    try {
        const extFile = Gio.File.new_for_path(extensionPath);
        const attrs = 'standard::type,standard::symlink-target';
        const info = extFile.query_info(attrs, Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, null);
        const type = info.get_file_type();
        const target = type === Gio.FileType.SYMBOLIC_LINK && info.has_attribute('standard::symlink-target')
            ? info.get_symlink_target()
            : null;
        const realExt = target
            ? (GLib.path_is_absolute(target)
                ? target
                : GLib.build_filenamev([GLib.path_get_dirname(extensionPath), target]))
            : extensionPath;
        const repoHub = GLib.build_filenamev([GLib.path_get_dirname(realExt), 'app', 'drop_hub.py']);
        if (type === Gio.FileType.DIRECTORY || target)
            candidates.push(repoHub);
    } catch (_e) {
        // fallback below
    }
    candidates.push(GLib.build_filenamev([extensionPath, '..', 'app', 'drop_hub.py']));
    candidates.push(GLib.build_filenamev([homeDir, '.local', 'bin', 'liquid-drop-hub']));
    return candidates.find(p => p && GLib.file_test(p, GLib.FileTest.EXISTS)) || '';
}
