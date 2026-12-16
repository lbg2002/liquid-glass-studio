import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import St from 'gi://St';
import {EDGE_SIZES, dockPoint, snapTarget} from './dropHubGeometry.js';

const MAX_RESTARTS = 4;

export function acceptsEdgeDrag(formats) {
    return formats.some(mime => mime.startsWith('image/') ||
        ['text/uri-list','x-special/gnome-copied-files','application/vnd.portal.filetransfer',
            'application/vnd.portal.files','application/vnd.code.uri-list','x-special/gnome-icon-list'].includes(mime));
}

export class DropHubCoordinator {
    constructor(extensionPath = '', onEdgeChanged = null) {
        this._extensionPath = extensionPath;
        this._onEdgeChanged = onEdgeChanged;
        this._enabled = false;
        this._edge = 'right';
        this._edgeOffset = null;
        this._monitorIndex = -1;
        this._destroyed = false;
        this._stopping = false;
        this._pendingRestart = false;
        this._draggingWindow = false;
        this._restartCount = 0;
        this._waylandClient = null;
        this._subprocess = null;
        this._window = null;
        this._winSigs = [];
        this._displaySig = 0;
        this._grabBeginSig = 0;
        this._grabEndSig = 0;
        this._monitorsSig = 0;
        this._panelHeightSig = 0;
        this._fullscreenSig = 0;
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
        this._edgeOffset = config?.dropHubOffsets?.[wantEdge] ?? null;
        this._wakeEnabled = config?.dropHubWake !== false;
        if (!this._wakeEnabled)
            this._setDragZone(false);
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
        if (!this._grabBeginSig && global.display) {
            this._grabBeginSig = global.display.connect('grab-op-begin', (_d, win, _op) => {
                if (win && win === this._window) {
                    this._draggingWindow = true;
                    this._previewEdge = this._edge;
                    this._previewSnap();
                    this._clearSnapTimers();
                }
            });
        }
        if (!this._grabEndSig && global.display) {
            this._grabEndSig = global.display.connect('grab-op-end', (_d, win, _op) => {
                if (this._draggingWindow && (!win || win === this._window)) {
                    this._draggingWindow = false;
                    try {
                        this._snapAfterDrag(win || this._window);
                    } finally {
                        this._hidePreview();
                    }
                }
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
                this._snapWindow();
            });
        }
    }

    // Forward only a drag-state bit. Never read the contents of the selection.
    _watchDragZone() {
        const type = Meta.SelectionType?.SELECTION_DND ?? Meta.SelectionType?.DND;
        if (this._selectionId || type == null)
            return;
        try {
            this._selection = global.display.get_selection();
            this._selectionId = this._selection.connect('owner-changed', (selection, kind, owner) => {
                if (kind !== type)
                    return;
                let eligible = false;
                if (owner && this._wakeEnabled) {
                    try {
                        const formats = selection.get_mimetypes(type) || [];
                        eligible = acceptsEdgeDrag(formats);
                    } catch (_) { /* GTK handle remains available */ }
                }
                this._setDragZone(eligible);
            });
        } catch (_) {
            this._selection = null;
        }
    }

    _setDragZone(active) {
        const channel = this._dragChannel;
        if (!channel || channel.failed)
            return;
        channel.desired = active;
        if (channel.busy || channel.sent === active)
            return;
        channel.busy = true;
        channel.sent = active;
        try {
            channel.stream.write_bytes_async(new GLib.Bytes(Uint8Array.of(active ? 1 : 0)),
                GLib.PRIORITY_DEFAULT, null, (stream, result) => {
                    try { stream.write_bytes_finish(result); } catch (_) { channel.failed = true; }
                    channel.busy = false;
                    if (this._dragChannel === channel)
                        this._setDragZone(channel.desired);
                });
        } catch (_) {
            channel.failed = true;
        }
    }

    _unwatchDragZone() {
        if (this._selectionId)
            this._selection.disconnect(this._selectionId);
        this._selectionId = 0;
        this._selection = this._dragChannel = null;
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
        const argv = [pythonBin, scriptPath, '--managed', '--drag-channel', '--edge', this._edge];

        const launcher = new Gio.SubprocessLauncher({
            flags: Gio.SubprocessFlags.STDIN_PIPE,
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
            this._dragChannel = {stream:proc.get_stdin_pipe(), sent:false, desired:false};
            this._watchDragZone();
            proc?.wait_async(null, () => {
                if (this._subprocess !== proc)
                    return;
                this._unwatchDragZone();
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
            if (this._draggingWindow)
                this._previewSnap();
            if (!this._repositioning && !this._draggingWindow)
                this._snapWindow();
        }));
        this._winSigs.push(win.connect('size-changed', () => {
            if (!this._repositioning && !this._draggingWindow)
                this._snapWindow();
        }));
        this._winSigs.push(win.connect('unmanaged', () => {
            if (this._window === win)
                this._detachWindow();
        }));

        this._snapWindow();
        this._scheduleFollowupSnaps([80, 280]);
    }

    _clearSnapTimers() {
        for (const tid of this._snapTimerIds) {
            try {
                GLib.source_remove(tid);
            } catch (_e) {
                // ignore
            }
        }
        this._snapTimerIds = [];
    }

    _scheduleFollowupSnaps(delaysMs = [80, 240]) {
        this._clearSnapTimers();
        for (const delayMs of delaysMs) {
            const tid = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delayMs, () => {
                this._snapTimerIds = this._snapTimerIds.filter(id => id !== tid);
                this._snapWindow();
                return GLib.SOURCE_REMOVE;
            });
            this._snapTimerIds.push(tid);
        }
    }

    _resolveMonitor(px = null, py = null) {
        const monitors = Main.layoutManager?.monitors || [];
        if (px !== null && py !== null && monitors.length > 0) {
            for (let i = 0; i < monitors.length; i++) {
                const m = monitors[i];
                if (px >= m.x && px < m.x + m.width && py >= m.y && py < m.y + m.height) {
                    this._monitorIndex = i;
                    return m;
                }
            }
        }
        if (this._monitorIndex >= 0 && this._monitorIndex < monitors.length)
            return monitors[this._monitorIndex];
        return Main.layoutManager?.primaryMonitor ?? Main.layoutManager?.currentMonitor ?? null;
    }

    _panelHeightForMonitor(mon) {
        if (!mon || mon !== Main.layoutManager?.primaryMonitor)
            return 0;
        const panelVisible = Boolean(Main.panel?.visible) && !Boolean(mon.inFullscreen);
        return panelVisible ? Math.round(Main.panel.height || 32) : 0;
    }

    _target() {
        const [px, py] = global.get_pointer();
        const mon = this._resolveMonitor(px, py);
        return mon ? snapTarget(mon, this._panelHeightForMonitor(mon), px, py, this._previewEdge) : null;
    }

    _previewSnap() {
        const target = this._target();
        if (!target)
            return;
        this._previewEdge = target.edge;
        if (!this._preview) {
            this._preview = new St.Widget({reactive: false, can_focus: false,
                style: 'background-color: rgba(140, 140, 140, 0.46); border: 1px solid rgba(220, 220, 220, 0.55); border-radius: 10px;'});
            Main.layoutManager.addTopChrome(this._preview, {affectsInputRegion: false, affectsStruts: false});
        }
        if (this._preview.width !== target.width || this._preview.height !== target.height)
            this._preview.set_size(target.width, target.height);
        if (this._preview.x !== target.x || this._preview.y !== target.y)
            this._preview.set_position(target.x, target.y);
    }

    _hidePreview() {
        this._previewEdge = null;
        if (this._preview) {
            Main.layoutManager.removeChrome(this._preview);
            this._preview.destroy();
            this._preview = null;
        }
    }

    _snapAfterDrag(win) {
        if (!win || this._destroyed)
            return;
        const target = this._target();
        if (!target)
            return;
        this._edge = target.edge;
        this._edgeOffset = target.offset;
        this._onEdgeChanged?.(target.edge, Math.round(target.offset * 100));
        this._snapWindow();
        this._scheduleFollowupSnaps([80, 240]);
    }

    _snapWindow() {
        const win = this._window;
        if (!win || this._destroyed || this._draggingWindow)
            return;
        const mon = this._resolveMonitor();
        if (!mon)
            return;
        const rect = win.get_frame_rect?.();
        const fallback = EDGE_SIZES[this._edge] || EDGE_SIZES.right;
        const width = (rect?.width > 0) ? rect.width : fallback.width;
        const height = (rect?.height > 0) ? rect.height : fallback.height;
        const panelH = this._panelHeightForMonitor(mon);
        const {x, y} = dockPoint(mon, panelH, this._edge, this._edgeOffset, {width, height});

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
        this._hidePreview();
        this._draggingWindow = false;
        this._clearSnapTimers();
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
    }

    _stop() {
        this._unwatchDragZone();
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
        if (this._grabBeginSig && global.display) {
            try {
                global.display.disconnect(this._grabBeginSig);
            } catch (_e) {
                // ignore
            }
            this._grabBeginSig = 0;
        }
        if (this._grabEndSig && global.display) {
            try {
                global.display.disconnect(this._grabEndSig);
            } catch (_e) {
                // ignore
            }
            this._grabEndSig = 0;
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
