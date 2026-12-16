import {DESCRIPTORS} from './registry.js';

function safe(fn){try{return fn();}catch{return undefined;}}

/** Only trusted, built-in factory closures and explicit eligibility callbacks.
 * Factories receive a narrow lifecycle context, never the IslandController.
 * The production caller has no external factories until pairing exists.
 */
export class BridgeCore {
    constructor({newScope,loaders={},eligibility=()=>({ok:false,reason:'UNPAIRED'}),
        onChanged=()=>{},clock=()=>0,descriptors=DESCRIPTORS}={}) {
        this._newScope=newScope;this._loaders=loaders;this._eligibility=eligibility;
        this._onChanged=onChanged;this._clock=clock;this._descriptors=descriptors;
        this._entries=new Map();this._prefs=null;this._suspended=false;this._epoch=0;this._destroyed=false;
    }
    configure(prefs) {
        if(this._destroyed)return;
        this._prefs=prefs;
        const wanted=new Set(prefs?.enabled&&!this._suspended?prefs.adapters:[]);
        for(const id of [...this._entries.keys()])if(!wanted.has(id))this._remove(id,'disabled');
        for(const d of this._descriptors){
            if(!wanted.has(d.id))continue;
            let e=this._entries.get(d.id);
            const local=prefs.prefs?.apps?.[d.id]??{};
            const policy={...local,power:prefs.power,appPower:local.power??'auto'};
            const sig=JSON.stringify(policy);
            // Eligibility is a synchronous, cached result, never a probe.
            let eligible;
            try{eligible=this._eligibility(d);}catch{eligible={ok:false,reason:'INTERNAL'};}
            if(!eligible?.ok||!Object.hasOwn(this._loaders,d.factoryKey)){
                if(e?.scope)this._remove(d.id,'denied');
                const reason=eligible?.reason||'COMPONENT_MISSING';
                if(!this._entries.has(d.id)||this._entries.get(d.id).reason!==reason){
                    this._entries.set(d.id,{id:d.id,state:'unavailable',reason,signature:sig});
                    this._changed();
                }
                continue;
            }
            if(e?.scope){
                if(e.signature!==sig){e.signature=sig;e.policy=policy;
                    try{e.adapter?.configure?.(policy);}catch{this._fail(e,'CONFIGURE');}}
                continue;
            }
            // A failed start is not retried by repeated configure/focus changes.
            if(e?.state==='failed')continue;
            this._start(d,policy,sig);
        }
    }
    _start(d,policy,signature){
        let scope;
        try{scope=this._newScope();}catch{
            this._entries.set(d.id,{id:d.id,state:'failed',reason:'SCOPE',signature});this._changed();return;
        }
        const e={id:d.id,state:'initializing',reason:null,epoch:++this._epoch,scope,signature,policy,adapter:null};
        this._entries.set(d.id,e);
        const alive=()=>!this._destroyed&&this._entries.get(d.id)===e&&scope.active;
        const ctx=Object.freeze({scope,epoch:e.epoch,clock:this._clock,
            current:alive,policy:()=>({...e.policy}),
            reportHealth:(state,reason=null)=>{if(alive()&&['ready','connected','active','degraded'].includes(state)){
                e.state=state;e.reason=typeof reason==='string'&&/^[A-Z_]{1,32}$/.test(reason)?reason:null;this._changed();
            }}});
        this._changed();
        Promise.resolve().then(()=>{
            if(!alive())return null;
            return this._loaders[d.factoryKey]();
        }).then(factory=>{
            if(!alive())return null;
            if(typeof factory!=='function')throw Error('Invalid built-in factory');
            return factory(d,ctx);
        }).then(async adapter=>{
            if(!adapter){if(alive())this._fail(e,'FACTORY');return;}
            if(!alive()){safe(()=>adapter.destroy());return;}
            e.adapter=adapter;
            await adapter.start?.(ctx);
            if(!alive())return;
            if(e.state==='initializing')e.state='ready';
            this._changed();
        }).catch(()=>{if(alive())this._fail(e,'START');});
    }
    _fail(e,reason){
        if(this._entries.get(e.id)!==e)return;
        this._remove(e.id,'fault');
        this._entries.set(e.id,{id:e.id,state:'failed',reason,signature:e.signature});this._changed();
    }
    _remove(id,reason){
        const e=this._entries.get(id);if(!e)return;
        this._entries.delete(id);
        // Invalidate first, then stop/cancel and destroy; late callbacks fail current().
        safe(()=>e.adapter?.stop?.(reason));
        safe(()=>e.scope?.destroy());
        safe(()=>e.adapter?.destroy?.());
        this._changed();
    }
    retry(id){
        if(this._entries.get(id)?.state==='failed')this._remove(id,'retry');
        this.configure(this._prefs);
    }
    setSuspended(value){
        if(this._suspended===value)return;
        this._suspended=value;this.configure(this._prefs);
    }
    status(){
        return [...this._entries.values()].map(e=>({id:e.id,state:e.state,reason:e.reason??null,epoch:e.epoch??null}));
    }
    _changed(){if(!this._destroyed)safe(()=>this._onChanged());}
    destroy(){
        if(this._destroyed)return;
        this._destroyed=true;
        for(const id of [...this._entries.keys()])this._remove(id,'destroy');
        this._prefs=null;this._loaders={};
    }
}
