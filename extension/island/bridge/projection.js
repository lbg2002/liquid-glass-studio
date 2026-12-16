// Fail-closed presentation, separate from private state. No actions until authenticated routing.
export function projectBridgeDownload(record,{visible=false,sensitive=false,locked=false,sharing=false}={}){
    if(!visible||locked||!record||record.type!=='download')return null;
    const p=record.progress,done=p?.done,total=p?.total;
    const valid=Number.isSafeInteger(done)&&done>=0&&Number.isSafeInteger(total)&&total>0&&done<=total;
    const estimated=p?.rateSource==='sample'&&Number.isFinite(p.ratePerSec)&&p.ratePerSec>0&&record.state==='running';
    const format=n=>{const units=['B','KiB','MiB','GiB','TiB'];let i=0;while(n>=1024&&i<units.length-1){n/=1024;i++;}return (i?n.toFixed(1):String(n))+' '+units[i];};
    const title=sensitive&&!sharing&&typeof record.title==='string'&&Array.from(record.title).length<=120&&!/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/u.test(record.title)?record.title:'浏览器下载';
    return {id:record.viewId,kind:'progress',sourceLabel:'下载',title,subtitle:record.state==='completed'?'下载完成':record.state==='failed'?'下载失败':record.state==='cancelled'?'下载取消':record.state==='paused'?'已暂停':valid?format(done)+' / '+format(total)+' · '+Math.floor(done/total*100)+'%'+(estimated?' · 约 '+format(p.ratePerSec)+'/s':''):Number.isSafeInteger(done)&&done>=0?'已接收 '+format(done)+' · 总量未知'+(estimated?' · 约 '+format(p.ratePerSec)+'/s':''):'总量未知',
        progress:valid?done/total:undefined,priority:record.state==='paused'?20:40,actions:[]};
}
