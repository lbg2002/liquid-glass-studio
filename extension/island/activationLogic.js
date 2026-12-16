// SPDX-License-Identifier: GPL-3.0-or-later
const MODES = new Set(['island', 'system', 'none']);
const STYLES = new Set(['scale', 'liquid', 'slide', 'fade']);
const APP_ID = /^[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*)+$/;
const PATH = /^\/(?:[A-Za-z0-9_]+\/)+window\/[0-9]+$/;
const ACTION = /^[A-Za-z0-9_-]{1,64}$/;
export const PINPLAN_APP = 'com.github.paperhead.BetterNotes';

export function desktopKey(value) {
    return typeof value === 'string' && /^[A-Za-z0-9_.-]{1,255}$/.test(value.trim())
        ? value.trim().replace(/\.desktop$/i,'').toLowerCase() : '';
}

export function parseActivationRules(values) {
    const rules = new Map();
    if (!Array.isArray(values)) return rules;
    for (const entry of values.slice(0,2048)) {
        if (typeof entry !== 'string') continue;
        const [id,mode,...rest] = entry.split('=');
        const key=desktopKey(id);
        if (!rest.length && key && MODES.has(mode)) rules.set(key,mode);
    }
    return rules;
}

export function parseAppearanceRules(values,kind) {
    const out=new Map();
    if(!Array.isArray(values))return out;
    for(const entry of values.slice(0,2048)){
        if(typeof entry!=='string')continue;
        const [id,value,...rest]=entry.split('='),key=desktopKey(id);
        if(!key||rest.length)continue;
        if(kind==='style'&&STYLES.has(value))out.set(key,value);
        if(kind==='duration'&&/^[1-4][0-9]{2}$/.test(value)&&Number(value)>=100&&Number(value)<=400)out.set(key,Number(value));
    }
    return out;
}

export function resolveActivationPolicy(config={}, appId='', powerMode='touch-only', systemAnimations=true) {
    const key=desktopKey(appId);
    const mode=config.islandActivationEnabled===false ? 'system' :
        (parseActivationRules(config.islandActivationAppRules).get(key) ??
            (MODES.has(config.islandActivationMode) ? config.islandActivationMode : 'island'));
    const raw=parseAppearanceRules(config.islandActivationDurationRules,'duration').get(key)??Number(config.islandActivationDurationMs);
    let duration=Number.isFinite(raw)&&raw>0?Math.max(100,Math.min(400,raw)):220;
    let style=parseAppearanceRules(config.islandActivationStyleRules,'style').get(key)??(STYLES.has(config.islandActivationStyle)?config.islandActivationStyle:'scale');
    if (config.batteryAnimation) {style='fade';duration=Math.min(duration,140);}
    const animate=mode==='island' && systemAnimations && !config.reduceMotion &&
        !['paused','eco-css'].includes(powerMode);
    return {mode,animate,style,duration};
}

export function sanitizeActivation(payload, appId, sender) {
    if (!payload || typeof sender !== 'string' || !sender.startsWith(':') ||
        typeof appId !== 'string' || appId.startsWith('agent:')) return null;
    const desktopEntry=typeof payload.desktopEntry==='string'?
        payload.desktopEntry.replace(/\.desktop$/,''):'';
    const raw=payload.activation;
    if (raw?.version===1 && APP_ID.test(desktopEntry) &&
        typeof raw.windowPath==='string' && raw.windowPath.length<=512 && PATH.test(raw.windowPath) &&
        typeof raw.actionId==='string' && ACTION.test(raw.actionId) &&
        Array.isArray(payload.actions) && payload.actions.some(a=>a?.id===raw.actionId))
        return {version:1,desktopEntry,windowPath:raw.windowPath,actionId:raw.actionId};
    if (payload.directActivation===true && desktopEntry===PINPLAN_APP &&
        /^pinplan:note:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(appId) &&
        Array.isArray(payload.actions) && payload.actions.some(a=>a?.id==='expand'))
        return {version:0,desktopEntry,actionId:'expand',noteId:appId.slice('pinplan:note:'.length)};
    return null;
}

export function directActionId(activity) {
    const act=activity?.activation;
    if (act && typeof act.actionId==='string' &&
        activity.actions?.some(a=>a.id===act.actionId)) return act.actionId;
    if (activity?.directActivation===true && activity.desktopEntry===PINPLAN_APP &&
        /^pinplan:note:[0-9a-f-]{36}$/i.test(activity.dbusAppId||activity.appId||'') &&
        activity.actions?.some(a=>a.id==='expand')) return 'expand';
    return null;
}

export function matchesDirectWindow(request, identity) {
    if (!request || !identity || identity.appId!==request.desktopEntry ||
        identity.sender!==request.sender || !identity.wayland) return false;
    if (request.version===1) return identity.path===request.windowPath;
    return request.version===0 && typeof identity.path==='string' &&
        /^\/com\/github\/paperhead\/BetterNotes\/window\/\d+$/.test(identity.path);
}

// Pure eligibility used both when scheduling and immediately before dispatch.
// A second expanded window for the same note is ambiguous, not a fallback.
export function directWindowReady(request,identity,state=null) {
    if(!matchesDirectWindow(request,identity)||!identity.mapped||identity.hidden)return false;
    return request.version===1||(Array.isArray(state)&&state.length===4&&
        state[0]===request.noteId&&state[1]==='expanded'&&typeof state[2]==='boolean'&&typeof state[3]==='boolean');
}
export function uniqueDirectCandidate(request,candidates) {
    // An unresolved legacy ActionGroup might belong to the same note.
    // Never interpret missing/malformed state as a proven non-match.
    if(request.version===0&&candidates.some(c=>matchesDirectWindow(request,c.identity)&&
        (!Array.isArray(c.state)||c.state.length!==4||typeof c.state[0]!=='string'||
         typeof c.state[1]!=='string'||typeof c.state[2]!=='boolean'||typeof c.state[3]!=='boolean')))return null;
    const ready=candidates.filter(c=>directWindowReady(request,c.identity,c.state));
    return ready.length===1?ready[0].key:null;
}

export function animationStart(origin, target, style) {
    if (!origin || !target || ![origin.x,origin.y,origin.width,origin.height,target.x,target.y,target.width,target.height].every(Number.isFinite) ||
        Math.min(origin.width,origin.height,target.width,target.height)<=0) return null;
    const sx=Math.max(.05,Math.min(1,origin.width/target.width));
    const sy=Math.max(.05,Math.min(1,origin.height/target.height));
    const x=origin.x+(origin.width-target.width*sx)/2;
    const y=origin.y+(origin.height-target.height*sy)/2;
    if(style==='fade')return {x:target.x,y:target.y,scale_x:1,scale_y:1,opacity:135};
    if(style==='slide')return {x:origin.x+(origin.width-target.width*.86)/2,y:origin.y,scale_x:.86,scale_y:.86,opacity:220};
    if(style==='liquid')return {x,y,scale_x:sx,scale_y:Math.max(.025,sy*.45),opacity:235};
    return {x,y,scale_x:sx,scale_y:sy,opacity:235};
}
