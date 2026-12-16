import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
import {ShadowChannel} from '../extension/island/bridge/shadowChannel.js';
const provider=new DbusActivityProvider(()=>{});
provider.start();
const visible=ARGV[2]==='visible';
const channel=new ShadowChannel({helper:ARGV[0],root:ARGV[1],owner:()=>provider.bridgeOwner(),emit:(d,b)=>provider.emitBridgeEvent(d,b),
    onChanged:()=>{
        if(visible)print(JSON.stringify(channel.cards()));
    }});
provider.setBridge(channel);channel.configure(['browser.chrome'],2000,visible?['browser.chrome']:[]);
new GLib.MainLoop(null,false).run();
