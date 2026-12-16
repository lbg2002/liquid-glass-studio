const browserAPI=globalThis.browser??globalThis.chrome;
const status=document.querySelector('#status'),on=document.querySelector('#enable'),off=document.querySelector('#disable'),pair=document.querySelector('#pair'),code=document.querySelector('#code');
const permission={permissions:['nativeMessaging']};
const labels={FORBIDDEN:'未授权或配对失败',DISABLED:'桌面联动未开放',REVOKED:'授权已撤销',OWNER_GONE:'桌面服务已退出',TIMEOUT:'连接超时',UNAVAILABLE:'未连接桌面组件'};
let busy=false;
async function refresh(){
    const local=await browserAPI.storage.local.get(['liquidBridgeEnabled','liquidBridgeReason','liquidBridgeToken']);
    const allowed=await browserAPI.permissions.contains(permission);
    status.textContent=local.liquidBridgeEnabled&&allowed?'已启用 · 按下载任务连接':labels[local.liquidBridgeReason]??'未启用';
    const paired=typeof local.liquidBridgeToken==='string'&&/^[a-f0-9]{64}$/.test(local.liquidBridgeToken);
    if(paired&&!local.liquidBridgeEnabled&&!local.liquidBridgeReason)status.textContent='已配对 · 尚未启用';
    on.disabled=busy||!paired||Boolean(local.liquidBridgeEnabled&&allowed);
    pair.disabled=busy;
    off.disabled=busy||(!allowed&&!local.liquidBridgeEnabled);
}
async function run(action){
    if(busy)return;
    busy=true;on.disabled=off.disabled=pair.disabled=true;
    try{await action();}catch{status.textContent='操作失败';}
    finally{busy=false;await refresh();}
}
pair.addEventListener('click',()=>run(async()=>{
    const value=code.value.trim();code.value='';
    if(!/^[a-f0-9]{32}$/.test(value))return;
    if(!await browserAPI.permissions.request(permission))return;
    const result=await browserAPI.runtime.sendMessage({op:'pair',code:value});
    if(!result?.ok){await browserAPI.storage.local.set({liquidBridgeReason:result?.reason??'UNAVAILABLE'});}
}));
on.addEventListener('click',()=>run(async()=>{
    // Must be requested in this explicit browser-page user gesture.
    if(!await browserAPI.permissions.request(permission))return;
    const result=await browserAPI.runtime.sendMessage({op:'enable'});
    if(!result?.ok)await browserAPI.permissions.remove(permission);
}));
off.addEventListener('click',()=>run(async()=>{
    await browserAPI.runtime.sendMessage({op:'disable'});
    await browserAPI.permissions.remove(permission);
}));
browserAPI.storage.onChanged.addListener(()=>{if(!busy)void refresh();});
void refresh();
