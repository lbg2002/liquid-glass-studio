import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export class ClockRelocator {
    constructor() {
        this._saved = null;
        this._wantRelocated = false;
        this._reparenting = false;
        this._trackedContainer = null;
        this._parentSigId = 0;
        this._destroySigId = 0;
        this._reassertIdleId = 0;
    }

    get isRelocated() {
        return Boolean(this._saved);
    }

    _clearIdle() {
        if (this._reassertIdleId) {
            GLib.source_remove(this._reassertIdleId);
            this._reassertIdleId = 0;
        }
    }

    _unwatchContainer() {
        this._clearIdle();
        if (this._trackedContainer) {
            if (this._parentSigId) {
                try {
                    this._trackedContainer.disconnect(this._parentSigId);
                } catch (_e) {
                    // ignore
                }
            }
            if (this._destroySigId) {
                try {
                    this._trackedContainer.disconnect(this._destroySigId);
                } catch (_e) {
                    // ignore
                }
            }
        }
        this._trackedContainer = null;
        this._parentSigId = 0;
        this._destroySigId = 0;
    }

    _watchContainer(dateContainer) {
        if (!dateContainer || this._trackedContainer === dateContainer)
            return;
        this._unwatchContainer();
        this._trackedContainer = dateContainer;
        this._parentSigId = dateContainer.connect('parent-set', () => {
            if (this._reparenting || !this._wantRelocated)
                return;
            const rightBox = Main.panel?._rightBox;
            if (!rightBox || dateContainer.get_parent() === rightBox)
                return;
            if (!this._reassertIdleId) {
                this._reassertIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
                    this._reassertIdleId = 0;
                    if (this._wantRelocated) {
                        const dc = Main.panel?.statusArea?.dateMenu?.container ?? null;
                        if (dc)
                            this._moveToRightBox(dc);
                    }
                    return GLib.SOURCE_REMOVE;
                });
            }
        });
        this._destroySigId = dateContainer.connect('destroy', () => {
            this._unwatchContainer();
            this._saved = null;
        });
    }

    _moveToRightBox(dateContainer) {
        const rightBox = Main.panel?._rightBox;
        if (!rightBox || !dateContainer)
            return;
        if (dateContainer.get_parent() === rightBox)
            return;
        this._reparenting = true;
        try {
            dateContainer.get_parent()?.remove_child(dateContainer);
            const quickContainer = Main.panel.statusArea.quickSettings?.container ?? null;
            if (quickContainer && quickContainer.get_parent() === rightBox) {
                const idx = rightBox.get_children().indexOf(quickContainer);
                rightBox.insert_child_at_index(dateContainer, Math.max(0, idx));
            } else {
                rightBox.add_child(dateContainer);
            }
            Main.panel?.queue_relayout?.();
        } finally {
            this._reparenting = false;
        }
    }

    sync(shouldRelocate) {
        this._wantRelocated = Boolean(shouldRelocate);
        const dateContainer = Main.panel?.statusArea?.dateMenu?.container ?? null;
        if (!dateContainer)
            return;

        if (this._wantRelocated) {
            if (!this._saved) {
                const parent = dateContainer.get_parent();
                if (parent) {
                    const index = Math.max(0, parent.get_children().indexOf(dateContainer));
                    this._saved = {parent, index};
                }
            }
            this._watchContainer(dateContainer);
            this._moveToRightBox(dateContainer);
            return;
        }

        this._unwatchContainer();
        if (this._saved) {
            const {parent, index} = this._saved;
            this._saved = null;
            if (parent && dateContainer.get_parent() !== parent) {
                this._reparenting = true;
                try {
                    dateContainer.get_parent()?.remove_child(dateContainer);
                    parent.insert_child_at_index(
                        dateContainer,
                        Math.min(index, parent.get_n_children()),
                    );
                    Main.panel?.queue_relayout?.();
                } finally {
                    this._reparenting = false;
                }
            }
        }
    }

    destroy() {
        this.sync(false);
        this._unwatchContainer();
        this._saved = null;
    }
}
