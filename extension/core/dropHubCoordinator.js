import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const EDGE_SIZES = {
    right: {width: 364, height: 456},
    left: {width: 364, height: 456},
    top: {width: 460, height: 344},
};
const MAX_RESTARTS = 4;

export class DropHubCoordinator {
    constructor(extensionPath = '') {
        this._extensionPath = extensionPath;
        this._enabled = false;
        this._edge = 'right';
        this._destroyed = false;
        this._stopping = false;
        this._pendingRestart = false;
        this._restartCount = 0;
        this._waylandClient = null;
        this._subprocess = null;
        this._window = null;
        this._winSigs = [];
        this._displaySig = 0;
        this._monitorsSig = 0;
        this._panelHeightSig = 0;
        this._fullscreenSig = 0;
        this._hiddenForFullscreen = false;
        this._wasMinimizedBeforeFullscreen = false;
        this._snapTimerIds = [];
        this._restartTimerId = 0;
        this._repositioning = false;
    }

    _resolveHubScript() {
        const candidates = [];
        try {
            const extFile = Gio.File.new_for_path(this._extensionPath);
            const info = extFile.query_info('standard::symlink-target', Gio.FileQueryInfoFlags.NONE, null);
            const target = info?.get_symlink_target?.();
            const realExt = target
                ? (GLib.path_is_absolute(target)
                    ? target
                    : GLib.build_filenamev([GLib.path_get_dirname(this._extensionPath), target]))
                : this._extensionPath;
            const repoHub = GLib.build_filenamev([GLib.path_get_dirname(realExt), 'app', 'drop_hub.py']);
            candidates.push(repoHub);
        } catch (_e) {
            // fallback below
        }
        candidates.push(GLib.build_filenamev([this._extensionPath, '..', 'app', 'drop_hub.py']));
        candidates.push(GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'liquid-drop-hub']));
        return candidates.find(p => p && GLib.file_test(p, GLib.FileTest.EXISTS)) || '';
    }

    update(config) {
        if (this._destroyed)
            return;
        const wantEnabled = Boolean(config?.islandEnableDropShelf !== false);
        const rawEdge = config?.dropHubEdge || 'right';
        const wantEdge = Object.hasOwn(EDGE_SIZES, rawEdge) ? rawEdge : 'right';

        if (!wantEnabled) {
            this._enabled = false;
            this._pendingRestart = false;
            this._restartCount = 0;
            this._stop();
            return;
        }

        if (!this._enabled)
            this._restartCount = 0;
        this._enabled = true;
        this._edge = wantEdge;

        if (!this._subprocess && !this._restartTimerId)
            this._start();
        else if (this._stopping)
            this._pendingRestart = true;
        else if (this._window)
            this._snapWindow();
    }

    _ensureWatchers() {
        if (!this._displaySig && global.display) {
            this._displaySig = global.display.connect('window-created', (_d, win) => {
                this._onWindowCreated(win);
            });
        }
        if (!this._monitorsSig && Main.layoutManager) {
            this._monitorsSig = Main.layoutManager.connect('monitors-changed', () => {
                this._snapWindow();
            });
        }
        if (!this._panelHeightSig && Main.panel) {
            this._panelHeightSig = Main.panel.connect('notify::height', () => {
                this._snapWindow();
            });
        }
        if (!this._fullscreenSig && global.display) {
            this._fullscreenSig = global.display.connect('in-fullscreen-changed', () => {
                this._syncFullscreenVisibility();
            });
        }
    }

    _syncFullscreenVisibility() {
        const win = this._window;
        if (!win || this._destroyed)
            return;
        const mon = Main.layoutManager?.primaryMonitor ?? Main.layoutManager?.currentMonitor;
        const inFs = Boolean(mon?.inFullscreen);
        try {
            if (inFs) {
                if (!this._hiddenForFullscreen) {
                    this._hiddenForFullscreen = true;
                    this._wasMinimizedBeforeFullscreen = Boolean(win.minimized);
                    win.unmake_above?.();
                    win.minimize?.();
                }
            } else if (this._hiddenForFullscreen) {
                const wasMin = this._wasMinimizedBeforeFullscreen;
                this._hiddenForFullscreen = false;
                this._wasMinimizedBeforeFullscreen = false;
                if (!wasMin)
                    win.unminimize?.();
                win.make_above?.();
                win.stick?.();
                this._snapWindow();
            }
        } catch (_e) {
            // ignore if window closing
        }
    }

    _start() {
        if (this._destroyed || !this._enabled || this._subprocess)
            return;
        const scriptPath = this._resolveHubScript();
        if (!scriptPath)
            return;

        this._ensureWatchers();
        this._stopping = false;

        const pythonBin = GLib.file_test('/usr/bin/python3', GLib.FileTest.IS_EXECUTABLE)
            ? '/usr/bin/python3'
            : 'python3';
        const argv = [pythonBin, scriptPath, '--managed', '--edge', this._edge];

        const launcher = new Gio.SubprocessLauncher({
            flags: Gio.SubprocessFlags.NONE,
        });
        try {
            let proc = null;
            if (Meta.WaylandClient?.new_subprocess) {
                this._waylandClient = Meta.WaylandClient.new_subprocess(global.context, launcher, argv);
                proc = this._waylandClient.get_subprocess();
            } else if (Meta.WaylandClient?.new) {
                this._waylandClient = Meta.WaylandClient.new(global.context, launcher);
                proc = this._waylandClient.spawnv(global.display, argv);
            } else {
                this._waylandClient = null;
                proc = launcher.spawnv(argv);
            }
            this._subprocess = proc;
            proc?.wait_async(null, () => {
                if (this._subprocess !== proc)
                    return;
                const exitedExpectedly = this._stopping || this._destroyed || !this._enabled;
                const shouldStartAfterStop = this._pendingRestart && this._enabled && !this._destroyed;
                this._stopping = false;
                this._pendingRestart = false;
                this._subprocess = null;
                this._waylandClient = null;
                this._detachWindow();

                if (shouldStartAfterStop) {
                    this._start();
                    return;
                }
                if (!exitedExpectedly && this._enabled && !this._destroyed &&
                    !this._restartTimerId && this._restartCount < MAX_RESTARTS) {
                    this._restartCount++;
                    this._restartTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 2500, () => {
                        this._restartTimerId = 0;
                        if (this._enabled && !this._destroyed && !this._subprocess)
                            this._start();
                        return GLib.SOURCE_REMOVE;
                    });
                }
            });
        } catch (_e) {
            this._waylandClient = null;
            this._subprocess = null;
        }
    }

    _onWindowCreated(win) {
        if (this._destroyed || !this._enabled || this._stopping || !win)
            return;
        let owned = false;
        if (this._waylandClient?.owns_window) {
            try {
                owned = Boolean(this._waylandClient.owns_window(win));
            } catch (_e) {
                owned = false;
            }
        } else {
            const wmClass = (win.get_wm_class?.() || win.get_wm_class_instance?.() || '').toLowerCase();
            const title = win.get_title?.() || '';
            owned = wmClass.includes('liquidshell.drophub') || title === 'Liquid Drop Hub';
        }
        if (!owned)
            return;
        const winType = win.get_window_type?.();
        if (winType !== undefined && winType !== Meta.WindowType.NORMAL)
            return;
        if (win.get_transient_for?.())
            return;

        this._restartCount = 0;
        this._detachWindow();
        this._window = win;

        try {
            if (typeof win.hide_from_window_list === 'function')
                win.hide_from_window_list();
            if (typeof this._waylandClient?.hide_from_window_list === 'function')
                this._waylandClient.hide_from_window_list(win);
        } catch (_e) {
            // ignore
        }
        try {
            win.make_above?.();
            win.stick?.();
        } catch (_e) {
            // ignore
        }

        this._winSigs.push(win.connect('position-changed', () => {
            if (!this._repositioning)
                this._snapWindow();
        }));
        this._winSigs.push(win.connect('size-changed', () => {
            if (!this._repositioning)
                this._snapWindow();
        }));
        this._winSigs.push(win.connect('unmanaged', () => {
            if (this._window === win)
                this._detachWindow();
        }));

        this._snapWindow();
        this._syncFullscreenVisibility();
        for (const delayMs of [80, 280]) {
            const tid = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delayMs, () => {
                this._snapTimerIds = this._snapTimerIds.filter(id => id !== tid);
                this._snapWindow();
                return GLib.SOURCE_REMOVE;
            });
            this._snapTimerIds.push(tid);
        }
    }

    _snapWindow() {
        const win = this._window;
        if (!win || this._destroyed)
            return;
        const mon = Main.layoutManager?.primaryMonitor ?? Main.layoutManager?.currentMonitor;
        if (!mon)
            return;
        const rect = win.get_frame_rect?.();
        const fallback = EDGE_SIZES[this._edge] || EDGE_SIZES.right;
        const width = (rect?.width > 0) ? rect.width : fallback.width;
        const height = (rect?.height > 0) ? rect.height : fallback.height;

        let x = mon.x + mon.width - width;
        let y = mon.y + Math.round((mon.height - height) * 0.42);
        if (this._edge === 'left') {
            x = mon.x;
        } else if (this._edge === 'top') {
            x = mon.x + Math.round((mon.width - width) / 2);
            const panelH = Main.panel?.visible ? Math.round(Main.panel.height || 32) : 0;
            y = mon.y + panelH;
        }

        if (rect && rect.x === x && rect.y === y)
            return;
        this._repositioning = true;
        try {
            win.move_frame(true, x, y);
        } catch (_e) {
            // ignore if window closing
        } finally {
            this._repositioning = false;
        }
    }

    _detachWindow() {
        for (const tid of this._snapTimerIds) {
            try {
                GLib.source_remove(tid);
            } catch (_e) {
                // ignore
            }
        }
        this._snapTimerIds = [];
        if (this._window) {
            for (const sid of this._winSigs) {
                try {
                    this._window.disconnect(sid);
                } catch (_e) {
                    // ignore
                }
            }
        }
        this._winSigs = [];
        this._window = null;
        this._hiddenForFullscreen = false;
        this._wasMinimizedBeforeFullscreen = false;
    }

    _stop() {
        this._stopping = true;
        if (this._restartTimerId) {
            GLib.source_remove(this._restartTimerId);
            this._restartTimerId = 0;
        }
        this._detachWindow();
        if (this._subprocess) {
            try {
                this._subprocess.send_signal(15);
            } catch (_e) {
                try {
                    this._subprocess.force_exit();
                } catch (_e2) {
                    // ignore
                }
            }
            if (this._destroyed) {
                this._subprocess = null;
                this._waylandClient = null;
            }
        } else {
            this._stopping = false;
            this._waylandClient = null;
        }
    }

    destroy() {
        this._destroyed = true;
        this._enabled = false;
        this._stop();
        if (this._displaySig && global.display) {
            try {
                global.display.disconnect(this._displaySig);
            } catch (_e) {
                // ignore
            }
            this._displaySig = 0;
        }
        if (this._monitorsSig && Main.layoutManager) {
            try {
                Main.layoutManager.disconnect(this._monitorsSig);
            } catch (_e) {
                // ignore
            }
            this._monitorsSig = 0;
        }
        if (this._panelHeightSig && Main.panel) {
            try {
                Main.panel.disconnect(this._panelHeightSig);
            } catch (_e) {
                // ignore
            }
            this._panelHeightSig = 0;
        }
        if (this._fullscreenSig && global.display) {
            try {
                global.display.disconnect(this._fullscreenSig);
            } catch (_e) {
                // ignore
            }
            this._fullscreenSig = 0;
        }
    }
}
