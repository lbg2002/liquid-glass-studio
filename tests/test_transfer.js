import {transferCard} from '../extension/island/providers/transfer.js';
const data = {id: 'a'.repeat(48), phase: 'ask', peer: '手机', current_file: 'secret.pdf',
    file_count: 2, total_bytes: 4000, address: '192.168.0.10'};
const card = transferCard(data);
if (card.actions[1]?.id !== 'accept' || !card.subtitle.includes('secret.pdf') || !card.title.includes('手机'))
    throw Error('incoming');
if (/secret|192\.168|手机/.test(JSON.stringify(transferCard(data, true))))
    throw Error('privacy mode');
const progress = transferCard({...data, phase: 'uploading', percent: 67});
if (progress.progress !== .67 || progress.actions[0]?.id !== 'cancel')
    throw Error('progress');
if (transferCard({...data, phase: 'done', incoming: true}).actions.length)
    throw Error('stale actions');
print('TRANSFER_CARDS_OK');
