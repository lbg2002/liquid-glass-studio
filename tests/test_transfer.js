import {transferCard} from '../extension/island/providers/transfer.js';
const data = {id: 'a'.repeat(48), phase: 'ask', incoming: true, peer: '手机', current_file: 'secret.pdf',
    file_count: 2, total_bytes: 4000, address: '192.168.0.10'};
const card = transferCard(data);
if (card.actions[1]?.id !== 'accept' || !card.subtitle.includes('secret.pdf') ||
    !card.title.includes('手机') || !card.transferTag.startsWith('2 项') || card.transferPercent)
    throw Error('incoming');
if (/secret|192\.168|手机/.test(JSON.stringify(transferCard(data, true))))
    throw Error('privacy mode');
const progress = transferCard({...data, phase: 'uploading', percent: 67, current_file: '长'.repeat(200)});
if (progress.progress !== .67 || progress.actions[0]?.id !== 'cancel' || progress.transferPercent !== '67%')
    throw Error('progress');
if (transferCard({...data, phase: 'uploading', percent: 100}).transferPercent !== '99%')
    throw Error('premature completion');
const batch = {...data, phase: 'done', day: '2026-12-19'};
const single = transferCard({...batch, file_count: 1});
const multiple = transferCard(batch);
for (const completed of [single, multiple]) {
    if (completed.actions.map(a => a.id).join(',') !== 'open,open-folder' ||
        completed.actions.map(a => a.label).join(',') !== '打开,打开目录' ||
        completed.transferPercent !== '100%' || completed.iconName === card.iconName)
        throw Error('completion actions');
}
if (single.subtitle !== 'secret.pdf' || !multiple.subtitle.includes(batch.day))
    throw Error('receipt label');
for (const other of [transferCard(batch,true),transferCard({...batch,incoming:false}),
    transferCard({...batch,phase:'error'}),transferCard({...batch,phase:'cancelled'})])
    if (other.actions.length) throw Error('unexpected file action');
print('TRANSFER_CARDS_OK');
