// Local read-only card. Never carry a resource path, action or app activation.
export function projectBridgeDownload(record,{visible=false,locked=false,sharing=false}={}){
    if(!visible||locked||sharing||!record||record.type!=='download')return null;
    const p=record.progress,done=p?.done,total=p?.total;
    const valid=Number.isSafeInteger(done)&&done>=0&&Number.isSafeInteger(total)&&total>0&&done<=total;
    const running=record.state==='running',terminal=['completed','failed','cancelled'].includes(record.state);
    const rate=running&&p?.rateSource==='sample'&&Number.isFinite(p.ratePerSec)&&p.ratePerSec>0;
    const format=n=>{const units=['B','KiB','MiB','GiB','TiB'];let i=0;while(n>=1024&&i<units.length-1){n/=1024;i++;}return (i?n.toFixed(1):String(n))+' '+units[i];};
    const size=Number.isSafeInteger(done)&&done>=0?format(done):'';
    let subtitle=valid?size+' / '+format(total)+' · '+Math.floor(done/total*100)+'%':size?'已接收 '+size+' · 总量未知':'总量未知';
    if(running&&valid&&done===total)subtitle+=' · 正在处理';
    if(rate)subtitle+=' · 约 '+format(p.ratePerSec)+'/s';
    if(running&&valid&&done<total&&Number.isFinite(p?.etaMs)&&p.etaMs>0&&['browser','derived'].includes(p.etaSource)){
        const sec=Math.ceil(p.etaMs/1000);
        const time=sec<60?sec+' 秒':sec<3600?Math.ceil(sec/60)+' 分钟':Math.ceil(sec/3600)+' 小时';
        subtitle+=' · '+(p.etaSource==='browser'?'浏览器预计 ':'估算剩余 ')+time;
    }
    if(record.state==='paused')subtitle='已暂停 · '+subtitle;
    if(record.state==='interrupted')subtitle='已中断 · '+subtitle;
    if(record.state==='queued')subtitle='等待下载';
    if(terminal)subtitle=({completed:'下载完成',failed:'下载失败',cancelled:'下载取消'})[record.state]+(size?' · '+size:'');
    const browser=record.adapterId==='browser.chrome'?'Chrome':record.adapterId==='browser.chromium'?'Chromium':record.adapterId==='browser.edge'?'Edge':record.adapterId==='browser.firefox'?'Firefox':'浏览器';
    return {id:record.viewId,kind:'progress',sourceLabel:browser,title:'浏览器下载',subtitle,
        iconName:'folder-download-symbolic',progress:valid&&!terminal?done/total:undefined,
        priority:terminal?38:record.state==='paused'?20:40,actions:[],canDismiss:false,canControl:false};
}
