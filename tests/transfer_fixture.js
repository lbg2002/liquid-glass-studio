// Only used on the private test bus. Match a specific loopback offer.
import GLib from 'gi://GLib';
import {TransferProvider} from '../extension/island/providers/transfer.js';

const loop = new GLib.MainLoop(null, false);
const id = ARGV[0];
if (!/^[a-f0-9]{48}$/.test(id))
    throw Error('missing test session');
let confirmed = false;
let done = false;
const provider = new TransferProvider(() => {
    const v = provider.rows.get(id);
    if (!v || v.peer !== '测试' || v.address !== '127.0.0.1')
        return;
    const card = provider.cards(false).find(a => a.id === 'transfer:' + id);
    if (!confirmed && card?.actions[1]?.id === 'accept') {
        confirmed = true;
        provider.respond(id, card.actions[1].id);
    } else if (confirmed && v.phase === 'done') {
        done = card?.actions.length === 2 && card.actions[0].id === 'open' && card.actions[1].id === 'open-folder' &&
            card.transferPercent === '100%' && card.subtitle.includes(v.day);
        loop.quit();
    }
}, () => {}, () => false);
provider.start('/nonexistent-test-extension');
GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 10, () => {
    loop.quit();
    return GLib.SOURCE_REMOVE;
});
loop.run();
provider.destroy();
if (!done)
    throw Error('missing island offer or completion');
print('ISLAND_ACCEPT_OK');
