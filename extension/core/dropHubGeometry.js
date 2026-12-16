// Normalized travel is measured across the space left after fitting the drawer.
export const EDGE_SIZES = {
    right: {width: 108, height: 520},
    left: {width: 108, height: 520},
    top: {width: 560, height: 108},
};

export function dockPoint(mon, panel, edge, offset, size = EDGE_SIZES[edge]) {
    const dx = Math.max(0, mon.width - size.width);
    const dy = Math.max(0, mon.height - panel - size.height);
    const fraction = Math.min(1, Math.max(0, offset ?? (edge === 'top' ? 0.5 : 0.42)));
    return {
        x: mon.x + (edge === 'top' ? Math.round(dx * fraction) : edge === 'right' ? dx : 0),
        y: mon.y + panel + (edge === 'top' ? 0 : Math.round(dy * fraction)),
    };
}

export function snapTarget(mon, panel, px, py, previous) {
    const distances = {top: py - mon.y - panel, left: px - mon.x, right: mon.x + mon.width - px};
    const closest = Math.min(...Object.values(distances));
    // Avoid flicker near diagonal boundaries while dragging.
    const edge = distances[previous] <= closest + 18 ? previous :
        Object.keys(distances).find(key => distances[key] === closest);
    const size = EDGE_SIZES[edge];
    const top = edge === 'top';
    const extent = top ? mon.width : mon.height - panel;
    const pointer = top ? px - mon.x : py - mon.y - panel;
    const span = extent - (top ? size.width : size.height);
    const delta = pointer - extent / 2;
    const fraction = span <= 0 || Math.abs(delta) <= 24 ? 0.5 : 0.5 + delta / span;
    const offset = Math.round(Math.max(0, Math.min(1, fraction)) * 100) / 100;
    const {x, y} = dockPoint(mon, panel, edge, offset);
    return {edge, offset, x: top ? x + size.width / 2 - 36 : edge === 'left' ? mon.x : mon.x + mon.width - 20,
        y: top ? y : y + size.height / 2 - 32, width: top ? 72 : 20, height: top ? 20 : 64};
}
