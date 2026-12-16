import {PageLease} from './page.mjs';
const api=globalThis.browser??globalThis.chrome,lease=new PageLease();
const title=document.querySelector('#title'),origin=document.querySelector('#origin'),status=document.querySelector('#status');
let timer=null,revision=0;
function render(){
    const data=lease.preview();
    title.textContent=data?.title??'';origin.textContent=data?.origin??'';
    status.textContent=data?'仅本地预览 · 桌面独立授权通道未开放':'预览未开启或已失效';
}
function clear(){
    revision++;lease.clear();if(timer!==null)clearTimeout(timer);timer=null;render();
}
document.querySelector('#preview').addEventListener('click',async()=>{
    clear();const rev=revision;
    try{
        const [tab]=await api.tabs.query({active:true,currentWindow:true});
        if(rev!==revision)return;
        if(lease.start(tab)){
            const fresh=await api.tabs.get(tab.id);
            if(rev!==revision)return;
            if(lease.verify(fresh))timer=setTimeout(clear,15000);
        }
    }catch{if(rev===revision)clear();}
    if(rev===revision)render();
});
document.querySelector('#clear').addEventListener('click',clear);
const invalidate=(id,change)=>{revision++;lease.invalidate(id,change);render();};
const removed=id=>{revision++;lease.removed(id);render();};
const active=info=>{revision++;lease.activated(info);render();};
api.tabs.onUpdated.addListener(invalidate);
api.tabs.onRemoved.addListener(removed);
api.tabs.onActivated.addListener(active);
window.addEventListener('pagehide',()=>{clear();api.tabs.onUpdated.removeListener(invalidate);api.tabs.onRemoved.removeListener(removed);api.tabs.onActivated.removeListener(active);},{once:true});
render();
