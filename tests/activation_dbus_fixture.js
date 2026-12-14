import GLib from 'gi://GLib';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
const pending=new Set();
const provider=new DbusActivityProvider(activities=>{
    for(const rec of activities) {
        if(rec.appId!=='qa:activation'||pending.has(rec.appId)||!rec.activation)continue;
        pending.add(rec.appId);
        GLib.timeout_add(GLib.PRIORITY_DEFAULT,200,()=>{
            if(!provider.emitDirectActivation(rec.appId,'restore'))throw Error('direct dispatch failed');
            return GLib.SOURCE_REMOVE;
        });
    }
});
provider.start();
new GLib.MainLoop(null,false).run();
