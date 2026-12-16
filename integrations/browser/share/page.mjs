// Gesture-scoped preview; deliberately no native transport until independently
// authorized. No URL, title, or token is persisted.
const TTL=15000;
function safeUrl(value){
    if(typeof value!=='string'||value.length>2048||/[\x00-\x20\x7f]/.test(value))return null;
    try{
        const u=new URL(value);
        if(!['https:','http:'].includes(u.protocol)||u.username||u.password)return null;
        // Do not forward possible tokens in query strings, fragments, or paths.
        // Only the origin is shareable by this experimental preview.
        return u.origin;
    }catch{return null;}
}
export function pageSnapshot(tab){
    if(!tab||tab.incognito!==false||!Number.isInteger(tab.id)||tab.id<0||!Number.isInteger(tab.windowId)||tab.windowId<0)return null;
    if(tab.status!=='complete')return null;
    const origin=safeUrl(tab.url);
    if(!origin)return null;
    const title=typeof tab.title==='string'?tab.title.replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g,' ').trim().slice(0,120):'';
    if(!title)return null;
    return {tabId:tab.id,windowId:tab.windowId,origin,title};
}
export class PageLease{
    constructor(clock=()=>Date.now()){
        this.clock=clock;this.value=null;
    }
    start(tab){
        this.clear();
        const snapshot=pageSnapshot(tab);
        if(!snapshot)return null;
        this.value={snapshot,url:tab.url,deadline:this.clock()+TTL};
        return this.preview();
    }
    preview(){
        if(!this.value||this.clock()>=this.value.deadline){this.clear();return null;}
        return {...this.value.snapshot};
    }
    invalidate(tabId,change){
        if(this.value?.snapshot.tabId!==tabId)return;
        if(Object.hasOwn(change,'url')||change.status==='loading'||Object.hasOwn(change,'title')||Object.hasOwn(change,'discarded'))this.clear();
    }
    removed(tabId){if(this.value?.snapshot.tabId===tabId)this.clear();}
    activated(info){if(this.value&&(this.value.snapshot.tabId!==info.tabId||this.value.snapshot.windowId!==info.windowId))this.clear();}
    verify(tab){
        const snapshot=this.preview(),next=pageSnapshot(tab);
        if(!snapshot||!next||this.value.url!==tab.url||Object.keys(snapshot).some(k=>snapshot[k]!==next[k])){
            this.clear();return null;
        }
        return snapshot;
    }
    remaining(){return this.value?Math.max(0,this.value.deadline-this.clock()):0;}
    clear(){this.value=null;}
}
