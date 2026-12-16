// Read-only transaction projection. No package names, paths, commands or control.
export function systemTaskProgress(props,uid){
    if(!Number.isInteger(uid)||uid<0||props?.Uid!==uid||typeof props.Sender!=='string'||!/^:\d+\.\d+$/.test(props.Sender))return null;
    if(!Number.isInteger(props.Role)||props.Role<=0)return null;
    const n=props.Percentage;
    return {progress:Number.isInteger(n)&&n>=0&&n<=100?n/100:undefined};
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
