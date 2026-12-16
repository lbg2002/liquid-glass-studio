import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
import {ShadowChannel} from '../extension/island/bridge/shadowChannel.js';
const provider=new DbusActivityProvider(()=>{});
provider.start();
const page=ARGV[2]==='page';
const visible=page||ARGV[2]==='visible';
const evidencePath=ARGV[3]??null;
let evidence=[];
if(evidencePath){
    const file=Gio.File.new_for_path(evidencePath);
    const info=file.query_info('standard::type',Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS,null);
    if(info.get_file_type()!==Gio.FileType.REGULAR)throw Error('fixture file not regular');
    evidence=[{id:'fixture:observed-download',root:file.get_parent().get_path(),path:evidencePath,at:GLib.get_monotonic_time()/1000}];
}
const channel=new ShadowChannel({helper:ARGV[0],root:ARGV[1],owner:()=>provider.bridgeOwner(),emit:(d,b)=>provider.emitBridgeEvent(d,b),
    onChanged:()=>{
        if(visible)print(JSON.stringify(channel.reconcile(evidence,{}).cards));
    }});
const adapter=page?'page.chrome':'browser.chrome';
provider.setBridge(channel);channel.configure([adapter],2000,visible?[adapter]:[]);
new GLib.MainLoop(null,false).run();
