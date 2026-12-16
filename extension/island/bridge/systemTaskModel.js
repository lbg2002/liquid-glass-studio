// Read-only transaction projection. No package names, paths, commands or control.
export function systemTaskProgress(props,uid){
    if(!Number.isInteger(uid)||uid<0||props?.Uid!==uid||typeof props.Sender!=='string'||!/^:\d+\.\d+$/.test(props.Sender))return null;
    if(!Number.isInteger(props.Role)||props.Role<=0)return null;
    const n=props.Percentage;
    // Use the original integer, not floor((n/100)*100): 29, 57 and 58
    // round down a percentage point when converted back through a float.
    return Number.isInteger(n)&&n>=0&&n<=100
        ?{progress:n/100,subtitle:n+'%'}
        :{progress:undefined,subtitle:'进度未知'};
}
export function systemTaskTerminal(exit,error){
    return exit===1&&!error?'软件事务完成':exit===3?'软件事务已取消':'软件事务未成功';
}
export class NotificationActions {
    constructor(){this.serial=0;this.live=new Map();}
    update(actions){
        const previous=this.live,next=new Map(),out=[];
        for(const [index,action] of [...(actions??[])].slice(0,3).entries()){
            if(typeof action?.activate!=='function')continue;
            const old=[...previous].find(([,entry])=>entry.action===action&&entry.label===String(action.label??'').trim());
            const id=old?old[0]:'action-'+(++this.serial);
            const label=String(action.label??'').trim();
            next.set(id,{action,label});out.push({id,label:label||'操作 '+(index+1),action});
        }
        this.live=next;return out;
    }
    take(id,current){
        const e=this.live.get(id);
        if(!e||!current?.includes(e.action)||String(e.action.label??'').trim()!==e.label)return null;
        // Each displayed action token is consumable once, even during reentry.
        this.live.delete(id);return e.action;
    }
}
