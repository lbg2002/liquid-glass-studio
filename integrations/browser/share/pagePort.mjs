// Popup-owned Native Messaging connection. No worker, automatic retry or heartbeat.
const HOST='io.github.lbg2002.liquid_page';
const HEX32=/^[a-f0-9]{32}$/;
const HEX64=/^[a-f0-9]{64}$/;
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));
export class PagePort{
    constructor(api,{onClosed=()=>{},timeout=3500}={}){
        this.api=api;this.onClosed=onClosed;this.timeout=timeout;
        this.port=null;this.pending=null;this.connected=false;this.used=false;
    }
    _open(){
        if(this.port)throw Error('BUSY');
        const port=this.api.runtime.connectNative(HOST);
        this.port=port;
        port.onMessage.addListener(v=>{
            if(this.port!==port)return;
            const p=this.pending;
            if(!p){this.close();return;}
            this.pending=null;clearTimeout(p.timer);
            if(v?.v!==1||v.op==='error'||!p.validate(v)){
                p.reject(Error('DENIED'));this.close();return;
            }
            p.resolve(v);
        });
        port.onDisconnect.addListener(()=>{
            // Reading lastError prevents an uncaught extension console warning.
            void this.api.runtime.lastError;
            if(this.port===port)this.close();
        });
    }
    _call(frame,validate){
        if(!this.port||this.pending)return Promise.reject(Error('BUSY'));
        return new Promise((resolve,reject)=>{
            const p={resolve,reject,validate,timer:setTimeout(()=>this.close(),this.timeout)};
            this.pending=p;
            try{this.port.postMessage({v:1,...frame});}catch{this.close();}
        });
    }
    async pair(code){
        if(!HEX32.test(code))throw Error('INVALID');
        this._open();
        try{
            const v=await this._call({op:'pair',code},v=>exact(v,['v','op','token','expiresAt'])&&v.op==='paired'&&typeof v.token==='string'&&HEX64.test(v.token)&&Number.isSafeInteger(v.expiresAt));
            return {token:v.token,expiresAt:v.expiresAt};
        }finally{this.close();}
    }
    async connect(token){
        if(typeof token!=='string'||!HEX64.test(token))throw Error('INVALID');
        this._open();
        await this._call({op:'connect',token},v=>exact(v,['v','op','minIntervalMs','maxActive'])&&v.op==='connected'&&Number.isInteger(v.minIntervalMs)&&v.minIntervalMs>=500&&v.minIntervalMs<=5000&&Number.isInteger(v.maxActive)&&v.maxActive>=1&&v.maxActive<=32);
        if(!this.port)throw Error('CLOSED');
        this.connected=true;
    }
    async share({title,origin,ttlMs}){
        if(!this.connected||this.used||!Number.isInteger(ttlMs)||ttlMs<1||ttlMs>15000)throw Error('INVALID');
        this.used=true;
        const v=await this._call({op:'page-preview',data:{title,origin,ttlMs}},v=>exact(v,['v','op','expiresInMs'])&&v.op==='page-accepted'&&Number.isInteger(v.expiresInMs)&&v.expiresInMs>=1&&v.expiresInMs<=ttlMs);
        return v.expiresInMs;
    }
    close(){
        const port=this.port,p=this.pending;
        this.port=null;this.pending=null;this.connected=false;this.used=false;
        if(p){clearTimeout(p.timer);p.reject(Error('CLOSED'));}
        if(port){try{port.disconnect();}catch{}this.onClosed();}
    }
}
