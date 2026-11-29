import Clutter from 'gi://Clutter';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {ProviderScope, safely} from './providerScope.js';

const LOCKS = [
    ['capslock', 'caps-lock', '大写锁定', 'caps-lock-symbolic'],
    ['numlock', 'num-lock', '数字锁定', 'num-lock-symbolic'],
];

function osdKind(iconName, label) {
    const text = `${iconName} ${label ?? ''}`.toLowerCase();
    if (/microphone|audio-input|mic-mute/.test(text))
        return 'mic';
    if (/keyboard|kbd/.test(text))
        return 'kbd';
    if (/brightness|display-backlight/.test(text))
        return 'brightness';
    return /volume|audio-volume/.test(text) ? 'volume' : 'osd';
}

export class SystemOsdProvider {
    constructor({onOsdEvent} = {}) {
        this._onOsdEvent = onOsdEvent;
        this._enabled = true;
        this._started = false;
        this._scope = null;
    }

    start() {
        this._started = true;
        this._sync();
    }

    setEnabled(enabled) {
        this._enabled = Boolean(enabled);
        this._sync();
    }

    destroy() {
        this._started = false;
        this._sync();
    }

    _sync() {
        if (!this._started || !this._enabled) {
            this._scope?.destroy();
            this._scope = null;
            return;
        }
        if (this._scope)
            return;
        const scope = this._scope = new ProviderScope();
        const manager = Main.osdWindowManager;
        if (typeof manager?.show === 'function') {
            const original = manager.show;
            const descriptor = Object.getOwnPropertyDescriptor(manager, 'show');
            const provider = this;
            const handle = (icon, label, level, maxLevel) => {
                if (scope.active && provider._onOsdEvent) {
                    const iconName = safely(() => icon?.get_names?.()?.[0]) ||
                        safely(() => icon?.to_string?.()) || '';
                    const kind = osdKind(iconName, label);
                    if (Number.isFinite(level) || kind !== 'osd')
                        return safely(() => {
                            provider._onOsdEvent({iconName, gicon: icon, label, level, maxLevel, kind});
                            return true;
                        });
                }
            };
            const install = (name, method, ownDescriptor, intercept) => {
                const hook = function (...args) {
                    if (!intercept(...args))
                        return method.apply(this, args);
                };
                manager[name] = hook;
                scope.defer(() => {
                    if (manager[name] !== hook)
                        return;
                    if (ownDescriptor)
                        Object.defineProperty(manager, name, ownDescriptor);
                    else
                        delete manager[name];
                });
            };
            install('show', original, descriptor, (...args) => {
                if (args.length >= 4 || typeof args[0] === 'number')
                    return handle(...args.slice(1));
                const [icon, label, levels] = args;
                const entries = Object.values(levels ?? {}).filter(Boolean);
                const level = entries.find(item => Number.isFinite(item.level)) ?? entries[0];
                return level && handle(icon, label, level.level, level.maxLevel);
            });
            if (typeof manager.showAll === 'function') {
                install('showAll', manager.showAll, Object.getOwnPropertyDescriptor(manager, 'showAll'), handle);
            }
        }

        const keymap = safely(() => Clutter.get_default_backend()?.get_default_seat()?.get_keymap());
        if (!keymap)
            return;
        for (const [kind, property, label, iconName] of LOCKS) {
            const getState = () => keymap[`get_${property.replace('-', '_')}_state`]();
            let previous = safely(getState);
            scope.connect(keymap, `notify::${property}-state`, () => {
                const active = safely(getState);
                if (typeof active !== 'boolean' || active === previous)
                    return;
                previous = active;
                this._onOsdEvent?.({kind, iconName, label: `${label}已${active ? '开启' : '关闭'}`, active});
            });
        }
    }
}
