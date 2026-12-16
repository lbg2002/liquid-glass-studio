import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {gioAsync} from '../providers/providerScope.js';

// Fixed system CSPRNG, bounded asynchronous refill. Never block Shell on
// entropy, never substitute Math.random. No periodic refill or daemon.
export class EntropyPool {
    constructor(onChanged=()=>{}) {
        this.onChanged=onChanged;this.bytes=new Uint8Array(0);
        this.cancel=new Gio.Cancellable();this.closed=false;this.busy=false;
    }
    get ready(){return !this.closed&&this.bytes.length>=64;}
    async fill(){
        if(this.closed||this.busy||this.bytes.length>=512)return;
        this.busy=true;let stream=null;
        try{
            stream=await gioAsync(Gio.File.new_for_path('/dev/urandom'),'read_async','read_finish',GLib.PRIORITY_DEFAULT,this.cancel);
            const block=await gioAsync(stream,'read_bytes_async','read_bytes_finish',4096,GLib.PRIORITY_DEFAULT,this.cancel);
            const bytes=block.get_data();
            if(bytes.length!==4096)throw Error('entropy unavailable');
            if(!this.closed){
                const joined=new Uint8Array(this.bytes.length+bytes.length);
                joined.set(this.bytes);joined.set(bytes,this.bytes.length);this.bytes.fill(0);this.bytes=joined;
                this.onChanged();
            }
        }catch{}finally{
            if(stream)try{await gioAsync(stream,'close_async','close_finish',GLib.PRIORITY_DEFAULT,null);}catch{}
            this.busy=false;
        }
    }
    take(n){
        if(this.closed||![16,32].includes(n)||this.bytes.length<n)throw Error('entropy unavailable');
        const value=Array.from(this.bytes.subarray(0,n),x=>x.toString(16).padStart(2,'0')).join('');
        const rest=this.bytes.slice(n);this.bytes.fill(0);this.bytes=rest;
        if(this.bytes.length<512)void this.fill();
        return value;
    }
    destroy(){if(this.closed)return;this.closed=true;this.cancel.cancel();this.bytes.fill(0);this.bytes=new Uint8Array(0);}
}
