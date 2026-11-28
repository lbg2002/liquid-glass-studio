import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export class ClockRelocator {
    constructor() {
        this._saved = null;
    }

    get isRelocated() {
        return Boolean(this._saved);
    }

    sync(shouldRelocate) {
        const dateContainer = Main.panel.statusArea.dateMenu?.container ?? null;
        if (!dateContainer)
            return;

        if (shouldRelocate) {
            if (!this._saved) {
                const parent = dateContainer.get_parent();
                if (parent) {
                    const index = Math.max(0, parent.get_children().indexOf(dateContainer));
                    this._saved = {parent, index};
                }
            }
            const rightBox = Main.panel._rightBox;
            if (rightBox && dateContainer.get_parent() !== rightBox) {
                dateContainer.get_parent()?.remove_child(dateContainer);
                const quickContainer = Main.panel.statusArea.quickSettings?.container ?? null;
                if (quickContainer && quickContainer.get_parent() === rightBox) {
                    const idx = rightBox.get_children().indexOf(quickContainer);
                    rightBox.insert_child_at_index(dateContainer, Math.max(0, idx));
                } else {
                    rightBox.add_child(dateContainer);
                }
            }
            return;
        }

        if (this._saved) {
            const {parent, index} = this._saved;
            this._saved = null;
            if (parent && dateContainer.get_parent() !== parent) {
                dateContainer.get_parent()?.remove_child(dateContainer);
                parent.insert_child_at_index(
                    dateContainer,
                    Math.min(index, parent.get_n_children()),
                );
            }
        }
    }

    destroy() {
        this.sync(false);
        this._saved = null;
    }
}
