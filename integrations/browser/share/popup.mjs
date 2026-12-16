import {PageLease} from './page.mjs';
import {PagePort} from './pagePort.mjs';
const api=globalThis.browser??globalThis.chrome,lease=new PageLease();
const title=document.querySelector('#title'),origin=document.querySelector('#origin'),status=document.querySelector('#status');
const share=document.querySelector('#share'),pair=document.querySelector('#pair'),code=document.querySelector('#code');
const TOKEN='pagePairingV1';
let timer=null,revision=0,link=null,busy=false,shared=false;
function render(message){
    const data=lease.preview();
    title.textContent=data?.title??'';origin.textContent=data?.origin??'';
    share.disabled=busy||shared||!data;pair.disabled=busy;
    status.textContent=message??(shared?'灵动岛已接收 · 短时预览':data?'仅预览 · 点击分享才发送':'预览未开启或已失效');
}
function clear(){
    revision++;lease.clear();if(timer!==null)clearTimeout(timer);timer=null;
    const previous=link;link=null;previous?.close();shared=false;busy=false;render();
}
function invalidate(){
    if(!lease.preview())clear();
    else if(!shared&&busy)clear();
    else render();
}
document.querySelector('#preview').addEventListener('click',async()=>{
    clear();const rev=revision;
    try{
        const [tab]=await api.tabs.query({active:true,currentWindow:true});
        if(rev!==revision)return;
        if(lease.start(tab)){
            const [fresh]=await api.tabs.query({active:true,currentWindow:true});
            if(rev!==revision)return;
            if(lease.verify(fresh))timer=setTimeout(clear,lease.remaining());
        }
    }catch{if(rev===revision)clear();}
    if(rev===revision)render();
});
pair.addEventListener('click',async()=>{
    if(busy)return;
    clear();const rev=revision;
    const value=code.value.trim();code.value='';
    if(!/^[a-f0-9]{32}$/.test(value)){render('配对码格式不正确');return;}
    busy=true;render('正在配对');
    let port;
    try{
        // Permission prompt only on this explicit pairing gesture.
        const allowed=await api.permissions.request({permissions:['nativeMessaging']});
        if(rev!==revision)return;
        if(!allowed)throw Error();
        port=new PagePort(api);link=port;
        const token=await port.pair(value);
        if(rev!==revision)return;
        await api.storage.local.set({[TOKEN]:token});
        if(rev===revision)render('配对成功 · 请选择网页');
    }catch{if(rev===revision)render('配对未完成 · 检查桌面组件与配对码');}
    finally{if(rev===revision){link=null;busy=false;pair.disabled=false;}}
});
document.querySelector('#forget').addEventListener('click',async()=>{
    clear();
    const rev=revision;
    try{await api.storage.local.remove(TOKEN);if(rev===revision)render('已清除本地配对 · 桌面授权请在管理器撤销');}catch{if(rev===revision)render('清除失败');}
});
share.addEventListener('click',async()=>{
    if(busy||shared||!lease.preview())return;
    const rev=revision;busy=true;render('正在连接灵动岛');
    let port;
    try{
        const entry=(await api.storage.local.get(TOKEN))[TOKEN];
        if(rev!==revision)return;
        if(!entry||!Number.isSafeInteger(entry.expiresAt)||entry.expiresAt*1000<=Date.now())throw Error();
        if(!await api.permissions.contains({permissions:['nativeMessaging']}))throw Error();
        if(rev!==revision)return;
        port=new PagePort(api,{onClosed:()=>{if(link===port&&rev===revision){link=null;shared=false;busy=false;lease.clear();if(timer!==null)clearTimeout(timer);timer=null;render('桌面预览已结束');}}});
        link=port;await port.connect(entry.token);
        if(rev!==revision||link!==port)return;
        // Revalidate identity after the asynchronous authentication, not before.
        const snapshot=lease.preview();
        if(!snapshot)throw Error();
        const [fresh]=await api.tabs.query({active:true,currentWindow:true});
        if(rev!==revision||link!==port)return;
        const data=lease.verify(fresh);
        if(!data)throw Error();
        const ttl=Math.min(15000,Math.floor(lease.remaining()));
        await port.share({title:data.title,origin:data.origin,ttlMs:ttl});
        if(rev!==revision||link!==port)return;
        shared=true;busy=false;render();
    }catch{
        if(rev===revision){const old=link;link=null;old?.close();busy=false;shared=false;render('未能分享 · 检查配对与桌面开关');}
    }
});
document.querySelector('#clear').addEventListener('click',clear);
const updated=(id,change)=>{if(lease.preview()?.tabId===id){lease.invalidate(id,change);invalidate();}};
const removed=id=>{if(lease.preview()?.tabId===id){lease.removed(id);invalidate();}};
const active=info=>{if(lease.preview()){lease.activated(info);invalidate();}};
api.tabs.onUpdated.addListener(updated);
api.tabs.onRemoved.addListener(removed);
api.tabs.onActivated.addListener(active);
window.addEventListener('pagehide',()=>{clear();code.value='';api.tabs.onUpdated.removeListener(updated);api.tabs.onRemoved.removeListener(removed);api.tabs.onActivated.removeListener(active);},{once:true});
render();
