// Fail-closed presentation, separate from private state. No actions until authenticated routing.
export function projectBridgeDownload(record,{visible=false,sensitive=false,locked=false,sharing=false}={}){
    if(!visible||locked||!record||record.type!=='download')return null;
    const p=record.progress,done=p?.done,total=p?.total;
    const valid=Number.isSafeInteger(done)&&done>=0&&Number.isSafeInteger(total)&&total>0&&done<=total;
    const title=sensitive&&!sharing&&typeof record.title==='string'&&Array.from(record.title).length<=120&&!/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/u.test(record.title)?record.title:'浏览器下载';
    return {id:record.viewId,kind:'progress',sourceLabel:'下载',title,subtitle:record.state==='completed'?'下载完成':record.state==='failed'?'下载失败':record.state==='cancelled'?'下载取消':record.state==='paused'?'已暂停':valid?Math.floor(done*100/total)+'%':Number.isSafeInteger(done)&&done>=0?'已接收 '+done+' B · 总量未知':'总量未知',
        progress:valid?done/total:undefined,priority:record.state==='paused'?20:40,actions:[]};
}
