/**
 * Persistent guard that keeps GNOME Shell's native notification banners
 * suppressed whenever Dynamic Island notification takeover is active,
 * even when panel menu close handlers reset `tray.bannerBlocked = false`.
 */

function drainNotificationQueue(tray) {
    if (Array.isArray(tray._notificationQueue) && tray._notificationQueue.length > 0) {
        tray._notificationQueue.length = 0;
        if (typeof tray.emit === 'function') {
            try {
                tray.emit('queue-changed');
            } catch (_e) {
                // ignore signal emission failure on mock or disposing tray
            }
        }
    }
}

export function installBannerGuard(tray, isSuppressedFn) {
    if (!tray || typeof tray._updateState !== 'function')
        return null;

    const ownDescriptor = Object.getOwnPropertyDescriptor(tray, '_updateState');
    const origUpdateState = tray._updateState;
    const state = {
        tray,
        origUpdateState,
        ownDescriptor,
        savedBannerBlocked: Boolean(tray._bannerBlocked),
        installed: true,
    };

    tray._updateState = function (...args) {
        const suppressed = Boolean(isSuppressedFn?.());
        if (suppressed) {
            if (!tray._bannerBlocked)
                state.savedBannerBlocked = false;
            tray._bannerBlocked = true;
            drainNotificationQueue(tray);
            if (tray._banner)
                tray.visible = false;
        }
        return origUpdateState.apply(tray, args);
    };

    return state;
}

export function uninstallBannerGuard(state) {
    if (!state?.installed || !state.tray)
        return;

    const { tray, ownDescriptor } = state;
    if (ownDescriptor)
        Object.defineProperty(tray, '_updateState', ownDescriptor);
    else
        delete tray._updateState;

    state.installed = false;
}

export function syncBannerSuppression(state, suppressed) {
    if (!state?.tray)
        return;

    const tray = state.tray;
    if (suppressed) {
        if ('bannerBlocked' in tray)
            tray.bannerBlocked = true;
        drainNotificationQueue(tray);
        if (typeof tray._updateState === 'function')
            tray._updateState();
    } else {
        uninstallBannerGuard(state);
        if ('bannerBlocked' in tray)
            tray.bannerBlocked = state.savedBannerBlocked;
    }
}
