import {downloadSnapshot,formatDownloadBytes} from '../extension/island/downloadModel.js';
function assert(v,m){if(!v)throw Error(m);}
const a=downloadSnapshot('未确认 503540.crdownload',1048576,true,null,1000);
assert(a.title==='浏览器下载','temporary title');
assert(a.progress===undefined && a.subtitle.includes('总量未知'),'never fake percent');
assert(a.subtitle.includes('1.0 MiB'),'observed bytes');
const b=downloadSnapshot('report.pdf.crdownload',2097152,true,a.sample,2000);
assert(b.title==='report.pdf' && b.subtitle.includes('1.0 MiB/s'),'write rate');
const c=downloadSnapshot('report.pdf',2097152,false,b.sample,2500);
assert(c.progress===1 && c.subtitle.includes('下载完成'),'completion');
assert(!downloadSnapshot('file.part',20,true,b.sample,3000).subtitle.includes('/s'),'negative rate hidden');
assert(!downloadSnapshot('file.part',2097153,true,b.sample,20000).subtitle.includes('/s'),'stale rate hidden');
assert(formatDownloadBytes(0)==='0 B','zero');
print('DOWNLOAD_MODEL_OK');
