// No credentials, paths or scopes in GSettings.
export const ADAPTER_IDS=Object.freeze(['browser.chrome','browser.chromium','browser.edge','browser.firefox','page.chrome']);
const IDS=new Set(ADAPTER_IDS);
const POWER=new Set(['auto','balanced','battery','eco']);
// A disabled privacy indicator must not disable the screen-sharing guard.
// Do not bind microphone/camera observers just to protect a bridge projection.
export function privacyObservation(config) {
    if(!config?.islandEnabled)return false;
    if(config.islandEnablePrivacy!==false)return 'indicators';
    const bridge=config.bridge;
    const visible=bridge?.enabled&&config.islandEnableDbusApi&&
        bridge.adapters?.some(id=>bridge.prefs?.apps?.[id]?.visible===true);
    return config.islandPrivateSharing||visible||(bridge?.enabled&&config.islandSystemTasks)
        ?'screen-only':false;
}

export function isBridgePrivateKey(k) {
    return typeof k==='string'&&(k.startsWith('island-bridge-')||['island-activation-style-rules','island-activation-duration-rules'].includes(k));
}
export function normalizeBridgePreferences(raw) {
    if(typeof raw!=='string'||raw.length>16384||new TextEncoder().encode(raw).length>16384)return null;
    let d;try{d=JSON.parse(raw);}catch{return null;}
    if(!d||typeof d!=='object'||Array.isArray(d))return null;
    if(!Object.keys(d).length)return {v:1,apps:{}};
    if(d.v!==1||Object.keys(d).some(k=>!['v','apps'].includes(k))||!d.apps||typeof d.apps!=='object'||Array.isArray(d.apps)||Object.keys(d.apps).length>32)return null;
    const apps={};
    for(const [id,p] of Object.entries(d.apps)){
        if(!IDS.has(id)||!p||typeof p!=='object'||Array.isArray(p))return null;
        for(const [k,v] of Object.entries(p))
            if(!(['visible','notify'].includes(k)&&typeof v==='boolean')&&!(k==='power'&&POWER.has(v)))return null;
        apps[id]={...p};
    }
    return {v:1,apps};
}
export function readBridgePreferences(s) {
    const off=()=>({enabled:false,adapters:[],power:'auto',prefs:{v:1,apps:{}}});
    const schema=s.settings_schema;
    if(!schema?.has_key('island-bridge-enabled')||!s.get_boolean('island-bridge-enabled'))return off();
    if(!['island-bridge-adapters','island-bridge-power','island-bridge-prefs'].every(k=>schema.has_key(k)))return off();
    const ids=s.get_strv('island-bridge-adapters'),power=s.get_string('island-bridge-power'),prefs=normalizeBridgePreferences(s.get_string('island-bridge-prefs'));
    if(!prefs||!POWER.has(power)||ids.length>32||ids.some(id=>!IDS.has(id)))return off();
    return {enabled:true,adapters:[...new Set(ids)],power,prefs};
}
