const status=document.querySelector('#status'),on=document.querySelector('#enable'),off=document.querySelector('#disable');
const permission={permissions:['nativeMessaging']};
const labels={FORBIDDEN:'未授权或配对失败',DISABLED:'桌面联动未开放',REVOKED:'授权已撤销',OWNER_GONE:'桌面服务已退出',TIMEOUT:'连接超时',UNAVAILABLE:'未连接桌面组件'};
let busy=false;
async function refresh(){
    const local=await chrome.storage.local.get(['liquidBridgeEnabled','liquidBridgeReason']);
    const allowed=await chrome.permissions.contains(permission);
    status.textContent=local.liquidBridgeEnabled&&allowed?'已启用 · 按下载任务连接':labels[local.liquidBridgeReason]??'未启用';
    on.disabled=busy||Boolean(local.liquidBridgeEnabled&&allowed);
    off.disabled=busy||(!allowed&&!local.liquidBridgeEnabled);
}
async function run(action){
    if(busy)return;
    busy=true;on.disabled=off.disabled=true;
    try{await action();}catch{status.textContent='操作失败';}
    finally{busy=false;await refresh();}
}
on.addEventListener('click',()=>run(async()=>{
    // Must be requested in this explicit browser-page user gesture.
    if(!await chrome.permissions.request(permission))return;
    const result=await chrome.runtime.sendMessage({op:'enable'});
    if(!result?.ok)await chrome.permissions.remove(permission);
}));
off.addEventListener('click',()=>run(async()=>{
    await chrome.runtime.sendMessage({op:'disable'});
    await chrome.permissions.remove(permission);
}));
chrome.storage.onChanged.addListener(()=>{if(!busy)void refresh();});
void refresh();
