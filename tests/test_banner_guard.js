import {
    installBannerGuard,
    syncBannerSuppression,
    uninstallBannerGuard,
} from '../extension/island/bannerGuard.js';

function assert(cond, msg) {
    if (!cond)
        throw new Error(`Assertion failed: ${msg}`);
}

class MockMessageTray {
    constructor() {
        this._bannerBlocked = false;
        this._notificationQueue = [];
        this._banner = null;
        this.visible = false;
        this.showCount = 0;
        this.emitted = [];
    }

    get bannerBlocked() {
        return this._bannerBlocked;
    }

    set bannerBlocked(v) {
        if (this._bannerBlocked === v)
            return;
        this._bannerBlocked = v;
        this._updateState();
    }

    emit(signalName) {
        this.emitted.push(signalName);
    }

    _updateState() {
        this.visible = !this._bannerBlocked && this._banner !== null;
        if (this._bannerBlocked)
            return;
        if (this._notificationQueue.length > 0) {
            this._banner = this._notificationQueue.shift();
            this.showCount++;
            this.visible = true;
        }
    }
}

// 1. Initial suppression blocks tray._bannerBlocked and drains existing queue
{
    const tray = new MockMessageTray();
    tray._notificationQueue.push({id: 'stale-1'});
    tray._banner = {id: 'active-1'};
    tray.visible = true;

    let suppressed = true;
    const guard = installBannerGuard(tray, () => suppressed);
    assert(guard !== null, 'installBannerGuard returns guard state');
    syncBannerSuppression(guard, true);

    assert(tray._bannerBlocked === true, 'initial suppression sets _bannerBlocked=true');
    assert(tray._notificationQueue.length === 0, 'initial suppression drains queue');
    assert(tray.visible === false, 'initial suppression hides active banner');
    assert(tray.emitted.includes('queue-changed'), 'draining non-empty queue emits queue-changed');
    assert(tray.showCount === 0, 'native banner was not shown');
}

// 2. Simulated panel.js menu close (tray.bannerBlocked = false) is immediately re-blocked
{
    const tray = new MockMessageTray();
    let suppressed = true;
    const guard = installBannerGuard(tray, () => suppressed);
    syncBannerSuppression(guard, true);

    // GNOME Shell ui/panel.js sets tray.bannerBlocked = false when closing a panel menu
    tray.bannerBlocked = false;
    assert(tray._bannerBlocked === true, 'menu close cannot unblock bannerBlocked while suppressed');
    assert(tray.showCount === 0, 'menu close does not trigger _showNotification');
    assert(guard.savedBannerBlocked === false, 'savedBannerBlocked records external unblock');

    // Turning suppression off afterwards restores the externally unblocked state (false)
    suppressed = false;
    syncBannerSuppression(guard, false);
    assert(tray._bannerBlocked === false, 'disabling suppression restores savedBannerBlocked=false');
}

// 3. Incoming notification queued while suppressed is drained without showing native banner
{
    const tray = new MockMessageTray();
    const suppressed = true;
    const guard = installBannerGuard(tray, () => suppressed);
    syncBannerSuppression(guard, true);

    // Simulate GNOME MessageTray._onNotificationRequestBanner queueing and calling _updateState()
    tray._notificationQueue.push({id: 'shot-1'});
    tray._updateState();
    assert(tray._notificationQueue.length === 0, 'queued notification drained during _updateState');
    assert(tray.showCount === 0, 'no native banner shown for queued notification');
    assert(tray.visible === false, 'tray remains hidden');

    uninstallBannerGuard(guard);
}

// 4. Toggling suppression off restores _updateState cleanly and allows native banners again
{
    const tray = new MockMessageTray();
    let suppressed = true;
    const guard = installBannerGuard(tray, () => suppressed);
    syncBannerSuppression(guard, true);
    assert(Object.getOwnPropertyDescriptor(tray, '_updateState') !== undefined, 'wrapper installed as own property');

    suppressed = false;
    syncBannerSuppression(guard, false);
    assert(Object.getOwnPropertyDescriptor(tray, '_updateState') === undefined,
        'prototype _updateState restored with no leftover own property');
    assert(tray._bannerBlocked === false, 'bannerBlocked restored to false');

    tray._notificationQueue.push({id: 'native-ok'});
    tray._updateState();
    assert(tray.showCount === 1, 'native banner works normally after suppression is turned off');
    assert(tray.visible === true, 'tray becomes visible again for native banner');
}

// 5. Preserves existing own-property _updateState descriptor if another extension wrapped it
{
    const tray = new MockMessageTray();
    let customCalls = 0;
    const protoUpdate = tray._updateState;
    const customDescriptor = {
        value: function (...args) {
            customCalls++;
            return protoUpdate.apply(this, args);
        },
        writable: true,
        enumerable: false,
        configurable: true,
    };
    Object.defineProperty(tray, '_updateState', customDescriptor);

    const guard = installBannerGuard(tray, () => true);
    syncBannerSuppression(guard, true);
    assert(customCalls >= 1, 'previous own _updateState wrapper is still invoked');

    syncBannerSuppression(guard, false);
    const restoredDesc = Object.getOwnPropertyDescriptor(tray, '_updateState');
    assert(restoredDesc?.value === customDescriptor.value, 'previous own _updateState descriptor restored');
}

print('BANNER_GUARD_OK');
