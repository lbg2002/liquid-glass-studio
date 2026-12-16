import {DownloadCollector} from '../shared/downloads.mjs';
import {NativePort} from '../shared/nativePort.mjs';
import {bindDownloadEvents} from './events.mjs';

const ENABLED='liquidBridgeEnabled';
const REASON='liquidBridgeReason';
const TOKEN='liquidBridgeToken';
const validToken=t=>typeof t==='string'&&/^[a-f0-9]{64}$/.test(t);
const CODES=new Set(['UNAVAILABLE','DISABLED','FORBIDDEN','REVOKED','OWNER_GONE','INVALID','TIMEOUT','LIMIT','BUSY','STALE','RATE_LIMIT','DENIED']);
const safe=e=>CODES.has(e?.message)?e.message:'UNAVAILABLE';
const permissions={permissions:['nativeMessaging']};

// The worker registers listeners synchronously. It never opens a native
// port merely because it was loaded, and never scans downloads on startup.
export function createWorker(api,{clock=()=>performance.now(),schedule=(ms,fn)=>setTimeout(fn,ms),cancel=clearTimeout}={}){
    let enabled=null,token=null,load=null,revision=0,probe=null,disposed=false;
    const stop=()=>{collector.stop();port.close();};
    const persistOff=reason=>{
        enabled=false;revision++;
        stop();
        const values={[ENABLED]:false,[REASON]:reason};
        if(reason==='REVOKED'){token=null;values[TOKEN]=null;}
        return api.storage.local.set(values).catch(()=>{});
    };
    const authorized=async()=>{
        if(disposed)return false;
        if(enabled===null){
            if(!load){
                const rev=revision;
                const pending=api.storage.local.get([ENABLED,TOKEN]).then(v=>{
                    if(revision===rev&&!disposed){token=validToken(v[TOKEN])?v[TOKEN]:null;enabled=v[ENABLED]===true&&token!==null;}
                }).finally(()=>{if(load===pending)load=null;});
                load=pending;
            }
            await load;
        }
        if(!enabled||!validToken(token)||disposed)return false;
        const rev=revision;
        const allowed=await api.permissions.contains(permissions);
        if(!allowed&&rev===revision)await persistOff('FORBIDDEN');
        return allowed&&enabled===true&&rev===revision&&!disposed;
    };
    const makePort=(onLost,onInterval=()=>{})=>new NativePort({
        connect:name=>api.runtime.connectNative(name),schedule,cancel,onLost,onInterval,credential:()=>token});
    const port=makePort(reason=>{if(!disposed)void persistOff(CODES.has(reason)?reason:'UNAVAILABLE');},
        ms=>{if(enabled&&!disposed)collector.setInterval(ms);});
    const collector=new DownloadCollector({
        query:async q=>{if(!await authorized())throw Error('DISABLED');return api.downloads.search(q);},
        publish:async (data,filename)=>{
            if(!await authorized())throw Error('DISABLED');
            const rev=revision,info=await port.ensure();
            if(revision!==rev||!await authorized())throw Error('DISABLED');
            collector.setInterval(info.minIntervalMs);
            collector.limit=info.maxActive;
            const match=info.features?.includes('match-v1')&&typeof filename==='string'&&filename.startsWith('/')&&filename.length<=4096;
            return port.publish(match?{...data,matchPath:filename}:data);
        },
        schedule,cancel,clock,
        onIdle:()=>{
            // Paused tasks have no live control authority. A later resume
            // event starts a fresh session and sequence, not an idle port.
            port.close();collector.stop();
        },
        onError:()=>{if(enabled!==false&&!disposed)void persistOff('UNAVAILABLE');}
    });
    const unbind=bindDownloadEvents(api.downloads,collector,async()=>{
        const ok=await authorized();
        if(ok)collector.start();
        return ok;
    });
    const settingsChanged=(changes,area)=>{
        if(area!=='local')return;
        if(Object.hasOwn(changes,TOKEN)){
            const nextToken=validToken(changes[TOKEN].newValue)?changes[TOKEN].newValue:null;
            if(nextToken!==token){token=nextToken;revision++;enabled=false;stop();probe?.close();void api.storage.local.set({[ENABLED]:false}).catch(()=>{});}
        }
        if(!Object.hasOwn(changes,ENABLED))return;
        const next=changes[ENABLED].newValue===true&&validToken(token);
        if(next!==enabled){revision++;enabled=next;if(!next){stop();probe?.close();}}
    };
    const removed=change=>{
        if(change.permissions?.includes('nativeMessaging')){probe?.close();void persistOff('FORBIDDEN');}
    };
    api.storage.onChanged.addListener(settingsChanged);
    api.permissions.onRemoved.addListener(removed);
    const enable=async()=>{
        if(disposed||probe)return {ok:false,reason:'BUSY'};
        if(await authorized())return {ok:true};
        if(!validToken(token))return {ok:false,reason:'FORBIDDEN'};
        if(!await api.permissions.contains(permissions))return {ok:false,reason:'FORBIDDEN'};
        if(probe||disposed)return {ok:false,reason:'BUSY'};
        const rev=revision;
        const p=makePort(()=>{});probe=p;
        try{
            await p.ensure();
            if(disposed||revision!==rev||!await api.permissions.contains(permissions)||revision!==rev)
                throw Error('DISABLED');
            // Only a successful authenticated handshake enables forwarding.
            enabled=true;revision++;
            await api.storage.local.set({[ENABLED]:true,[REASON]:null});
            return {ok:true};
        }catch(e){
            const reason=safe(e);
            if(revision===rev&&!disposed)await persistOff(reason);
            return {ok:false,reason};
        }finally{p.close();if(probe===p)probe=null;}
    };
    const pair=async code=>{
        if(disposed||probe||typeof code!=='string'||!(/^[a-f0-9]{32}$/).test(code))return {ok:false,reason:'FORBIDDEN'};
        if(!await api.permissions.contains(permissions)||probe||disposed)return {ok:false,reason:'FORBIDDEN'};
        // Stop any prior session before establishing another profile binding.
        await persistOff('DISABLED');
        if(disposed||probe)return {ok:false,reason:'BUSY'};
        const rev=revision,p=makePort(()=>{});probe=p;
        try{
            const result=await p.pair(code);
            if(disposed||revision!==rev||!await api.permissions.contains(permissions)||revision!==rev)throw Error('DISABLED');
            token=result.token;revision++;
            await api.storage.local.set({[TOKEN]:token,[ENABLED]:false,[REASON]:null});
            return {ok:true};
        }catch(e){return {ok:false,reason:safe(e)};}
        finally{p.close();if(probe===p)probe=null;}
    };
    const message=(msg,sender,reply)=>{
        if(sender.id!==api.runtime.id||sender.url!==api.runtime.getURL('chromium/options.html')||sender.tab?.incognito||
            !msg||typeof msg!=='object')return false;
        if(msg.op==='pair'&&Object.keys(msg).length===2&&Object.hasOwn(msg,'code'))pair(msg.code).then(reply,()=>reply({ok:false,reason:'UNAVAILABLE'}));
        else if(Object.keys(msg).length!==1)return false;
        else if(msg.op==='enable')enable().then(reply,()=>reply({ok:false,reason:'UNAVAILABLE'}));
        else if(msg.op==='disable'){
            probe?.close();
            persistOff('DISABLED').then(()=>reply({ok:true}));
        }else return false;
        return true;
    };
    api.runtime.onMessage.addListener(message);
    return {dispose(){
        if(disposed)return;
        disposed=true;revision++;enabled=false;probe?.close();stop();unbind();
        api.storage.onChanged.removeListener(settingsChanged);
        api.permissions.onRemoved.removeListener(removed);
        api.runtime.onMessage.removeListener(message);
    }};
}

const browserAPI=globalThis.browser??globalThis.chrome;
if(browserAPI?.runtime?.id)createWorker(browserAPI);
