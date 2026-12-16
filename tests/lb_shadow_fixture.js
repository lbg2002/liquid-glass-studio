import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
import {ShadowChannel} from '../extension/island/bridge/shadowChannel.js';
const provider=new DbusActivityProvider(()=>{});
provider.start();
const channel=new ShadowChannel({helper:ARGV[0],root:ARGV[1],owner:()=>provider.bridgeOwner(),emit:(d,b)=>provider.emitBridgeEvent(d,b)});
provider.setBridge(channel);channel.configure(['browser.chrome'],2000);
new GLib.MainLoop(null,false).run();
