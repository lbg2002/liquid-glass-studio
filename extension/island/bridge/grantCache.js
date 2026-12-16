// Private credentials, never passed to View, status or generic config.
// Inject a bounded asynchronous reader. Invalidation revokes authority
// synchronously; only the latest complete read may publish a replacement.
import {decodeFrame,HEX32,HEX64} from './protocol.js';
const ALLOWED={
    'browser.chrome':new Set(['downloads.read','downloads.match','downloads.control','sensitive.show','notifications.show','files.reveal','files.open','transfer.add','transfer.auto']),
    'browser.chromium':new Set(['downloads.read','downloads.match','downloads.control','sensitive.show','notifications.show','files.reveal','files.open','transfer.add','transfer.auto']),
    'browser.edge':new Set(['downloads.read','downloads.match','downloads.control','sensitive.show','notifications.show','files.reveal','files.open','transfer.add','transfer.auto']),
    'browser.firefox':new Set(['downloads.read','downloads.match','downloads.control','sensitive.show','notifications.show','files.reveal','files.open','transfer.add','transfer.auto']),
    'manager':new Set(['bridge.inspect']),
    'page.chrome':new Set(['pages.preview']),
};
const KEYS=['v','profileRef','adapterId','generation','key','scopes','expiresAt'];
function exact(o,keys){return o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));}
export function decodeGrantSnapshot(raw,selected,wall){
    const doc=decodeFrame(raw);
    if(!exact(doc,['v','grants'])||doc.v!==1||!Array.isArray(doc.grants)||doc.grants.length>32)throw Error('INVALID');
    const out=new Map();
    for(const g of doc.grants){
        if(!exact(g,KEYS)||g.v!==1||!Object.hasOwn(ALLOWED,g.adapterId)||!selected.has(g.adapterId)||
           typeof g.profileRef!=='string'||!HEX32.test(g.profileRef)||out.has(g.profileRef)||
           typeof g.generation!=='string'||!HEX32.test(g.generation)||typeof g.key!=='string'||!HEX64.test(g.key)||
           !Number.isSafeInteger(g.expiresAt)||!Array.isArray(g.scopes)||!g.scopes.length||
           g.scopes.length>16||g.scopes.some(s=>!ALLOWED[g.adapterId].has(s))||new Set(g.scopes).size!==g.scopes.length)
            throw Error('INVALID');
        if(g.scopes.some(s=>['downloads.match','downloads.control','files.reveal','files.open','transfer.add','transfer.auto'].includes(s))&&!g.scopes.includes('downloads.read'))throw Error('INVALID');
        if(g.scopes.includes('transfer.auto')&&!g.scopes.includes('transfer.add'))throw Error('INVALID');
        if(g.expiresAt>wall)out.set(g.profileRef,Object.freeze({...g,scopes:Object.freeze([...g.scopes])}));
    }
    return out;
}
export class GrantCache {
    constructor({read,wallClock,onChanged=()=>{}}){
        this.read=read;this.wallClock=wallClock;this.onChanged=onChanged;
        this.entries=new Map();this.selected=new Set();this.revision=0;
        this.running=false;this.dirty=false;this.closed=false;this.state='disabled';
    }
    configure(adapters){
        if(this.closed)return;
        const next=new Set(adapters);
        if([...next].some(x=>!Object.hasOwn(ALLOWED,x)))throw Error('INVALID');
        if(next.size===this.selected.size&&[...next].every(x=>this.selected.has(x)))return;
        this.selected=next;this.invalidate();
    }
    invalidate(reload=true){
        if(this.closed)return;
        this.revision++;
        this.entries.clear();
        this.state=this.selected.size?'loading':'disabled';
        this.dirty=reload&&Boolean(this.selected.size);
        this.onChanged();
        this._drain();
    }
    async _drain(){
        if(this.closed||this.running||!this.dirty)return;
        this.running=true;
        try{
            while(!this.closed&&this.dirty){
                this.dirty=false;
                const revision=this.revision,selected=new Set(this.selected);
                let entries=null;
                try{entries=decodeGrantSnapshot(await this.read([...selected]),selected,this.wallClock());}catch{}
                if(this.closed||revision!==this.revision)continue;
                this.entries=entries??new Map();
                this.state=entries?'ready':'unavailable';
                this.onChanged();
            }
        }finally{this.running=false;}
    }
    get(adapter,profile){
        if(this.closed||this.state!=='ready'||!this.selected.has(adapter))return null;
        const g=this.entries.get(profile);
        return g?.adapterId===adapter&&g.expiresAt>this.wallClock()?g:null;
    }
    status(){return {state:this.state,count:this.entries.size};}
    destroy(){
        if(this.closed)return;
        this.closed=true;this.revision++;this.dirty=false;this.entries.clear();this.selected.clear();
        this.state='disabled';this.onChanged();
    }
}
