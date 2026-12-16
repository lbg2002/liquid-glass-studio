// Isolated test-only grants and entropy. Never imported by Shell runtime.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
import {BridgeSessions} from '../extension/island/bridge/sessions.js';
import {bridgeProof} from '../extension/island/bridge/proof.js';
const bus=Gio.DBus.session,path='/io/github/lbg2002/LiquidShell/Island',iface='io.github.lbg2002.LiquidShell.Island';
const key='ab'.repeat(32),profile='01'.repeat(16),generation='02'.repeat(16);
function entropy(n){
    const stream=Gio.File.new_for_path('/dev/urandom').read(null);
    try{
        const bytes=stream.read_bytes(n,null).get_data();
        if(bytes.length!==n)throw Error('short entropy');
        return Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('');
    }finally{stream.close(null);}
}
// Optional synthetic grant path for end-to-end pairing tests only.
const grantPath=ARGV[0]??null;
const bridge=new BridgeSessions({
    clock:()=>GLib.get_monotonic_time()/1000,wallClock:()=>Math.floor(Date.now()/1000),
    randomHex:entropy,proof:bridgeProof,digest:s=>GLib.compute_checksum_for_data(GLib.ChecksumType.SHA256,new TextEncoder().encode(s)),
    grant:(a,p)=>{
        if(grantPath){try{const [,bytes]=GLib.file_get_contents(grantPath);const g=JSON.parse(new TextDecoder().decode(bytes));return g.adapterId===a&&g.profileRef===p?g:null;}catch{return null;}}
        return a==='browser.chrome'&&p===profile?{adapterId:a,profileRef:p,key,generation,scopes:['downloads.read'],expiresAt:Math.floor(Date.now()/1000)+60}:null;
    },
    owner:()=>bus.get_unique_name(),
    schedule:(ms,cb)=>GLib.timeout_add(GLib.PRIORITY_DEFAULT,ms,()=>{cb();return GLib.SOURCE_REMOVE;}),
    cancel:id=>GLib.Source.remove(id),
    emit:(dest,body)=>bus.emit_signal(dest,path,iface,'BridgeEvent',new GLib.Variant('(s)',[JSON.stringify(body)])),
});
const provider=new DbusActivityProvider({bridge});
provider.start();
new GLib.MainLoop(null,false).run();
