import {DownloadCollector} from '../shared/downloads.mjs';
import {NativePort} from '../shared/nativePort.mjs';
import {bindDownloadEvents} from './events.mjs';

const ENABLED='liquidBridgeEnabled';
const REASON='liquidBridgeReason';
const CODES=new Set(['UNAVAILABLE','DISABLED','FORBIDDEN','REVOKED','OWNER_GONE','INVALID','TIMEOUT','LIMIT','BUSY','STALE','RATE_LIMIT','DENIED']);
const safe=e=>CODES.has(e?.message)?e.message:'UNAVAILABLE';
const permissions={permissions:['nativeMessaging']};

// The worker registers listeners synchronously. It never opens a native
// port merely because it was loaded, and never scans downloads on startup.
export function createWorker(api,{clock=()=>performance.now(),schedule=(ms,fn)=>setTimeout(fn,ms),cancel=clearTimeout}={}){
    let enabled=null,load=null,revision=0,probe=null,disposed=false;
    const stop=()=>{collector.stop();port.close();};
    const persistOff=reason=>{
        enabled=false;revision++;
        stop();
        return api.storage.local.set({[ENABLED]:false,[REASON]:reason}).catch(()=>{});
    };
    const authorized=async()=>{
        if(disposed)return false;
        if(enabled===null){
            if(!load){
                const rev=revision;
                const pending=api.storage.local.get(ENABLED).then(v=>{
                    if(revision===rev&&!disposed)enabled=v[ENABLED]===true;
                }).finally(()=>{if(load===pending)load=null;});
                load=pending;
            }
            await load;
        }
        if(!enabled||disposed)return false;
        const rev=revision;
        const allowed=await api.permissions.contains(permissions);
        if(!allowed&&rev===revision)await persistOff('FORBIDDEN');
        return allowed&&enabled===true&&rev===revision&&!disposed;
    };
    const makePort=onLost=>new NativePort({connect:name=>api.runtime.connectNative(name),schedule,cancel,onLost});
    const port=makePort(reason=>{if(!disposed)void persistOff(CODES.has(reason)?reason:'UNAVAILABLE');});
    const collector=new DownloadCollector({
        query:async q=>{if(!await authorized())throw Error('DISABLED');return api.downloads.search(q);},
        publish:async data=>{
            if(!await authorized())throw Error('DISABLED');
            const rev=revision,info=await port.ensure();
            if(revision!==rev||!await authorized())throw Error('DISABLED');
            collector.setInterval(info.minIntervalMs);
            collector.limit=info.maxActive;
            return port.publish(data);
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
        if(area!=='local'||!Object.hasOwn(changes,ENABLED))return;
        const next=changes[ENABLED].newValue===true;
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
    const message=(msg,sender,reply)=>{
        if(sender.id!==api.runtime.id||sender.url!==api.runtime.getURL('chromium/options.html')||sender.tab?.incognito||
            !msg||Object.keys(msg).length!==1)return false;
        if(msg.op==='enable')enable().then(reply,()=>reply({ok:false,reason:'UNAVAILABLE'}));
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

if(typeof chrome!=='undefined'&&chrome.runtime?.id)createWorker(chrome);
