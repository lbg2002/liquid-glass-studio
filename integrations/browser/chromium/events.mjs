// Register at worker startup; the future worker provides paired authorization
// and collector. These callbacks never forward a raw DownloadItem.
export function bindDownloadEvents(api,collector,authorized){
    let disposed=false;
    function hint(id,reason){
        if(!Number.isSafeInteger(id)||id<0||disposed)return;
        Promise.resolve().then(()=>authorized()).then(ok=>{
            if(ok===true&&!disposed)collector.hint(id,reason);
        }).catch(()=>{});
    }
    const created=item=>{if(item?.incognito===false)hint(item.id,'created');};
    const changed=delta=>{
        if(delta&&(delta.state||delta.paused||delta.error||delta.canResume||delta.totalBytes||delta.filename||delta.danger))hint(delta.id,'changed');
    };
    const erased=id=>{if(!disposed)collector.forget(id);};
    api.onCreated.addListener(created);
    api.onChanged.addListener(changed);
    api.onErased.addListener(erased);
    return ()=>{
        if(disposed)return;disposed=true;
        api.onCreated.removeListener(created);
        api.onChanged.removeListener(changed);
        api.onErased.removeListener(erased);
        collector.stop();
    };
}
