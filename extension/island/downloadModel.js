// File-system observations, not browser network telemetry.
export function formatDownloadBytes(value) {
    let n=Math.max(0,Number.isFinite(value)?value:0);
    const units=['B','KiB','MiB','GiB','TiB'];
    let i=0;
    while(n>=1024 && i<units.length-1){n/=1024;i++;}
    return (i?n.toFixed(n<10?1:0):Math.round(n).toString())+' '+units[i];
}

export function downloadSnapshot(filename, bytes, temporary, previous, nowMs) {
    const size=Math.max(0,Number.isFinite(bytes)?bytes:0);
    const elapsed=previous?nowMs-previous.nowMs:0;
    const delta=previous?size-previous.size:0;
    const speed=temporary&&elapsed>=250&&elapsed<=10000&&delta>0?delta*1000/elapsed:0;
    const name=String(filename||'').replace(/\.(crdownload|part|tmp)$/i,'');
    const unknown=/^(?:unconfirmed|未确认)\s*\d*$/i.test(name)||!name;
    return {
        title: temporary&&unknown?'浏览器下载':name,
        subtitle: temporary?'已写入 '+formatDownloadBytes(size)+(speed?' · '+formatDownloadBytes(speed)+'/s':'')+' · 总量未知':
            '下载完成 · '+formatDownloadBytes(size),
        progress:temporary?undefined:1,
        sample:{size,nowMs},
        sizeBytes:size,
    };
}
