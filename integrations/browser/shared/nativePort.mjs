// One port per active collector, one outstanding request. No heartbeats or
// autonomous retry. The server is authenticated by the local native host.
export const HOST='io.github.lbg2002.liquid_bridge';
const ERRORS=new Set(['INVALID','TOO_LARGE','TRUNCATED','FORBIDDEN','REVOKED','OWNER_GONE','DISABLED','UNAVAILABLE','LIMIT','BUSY','STALE','RATE_LIMIT','DENIED','TIMEOUT','WRITE_FAILED']);
const exact=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
export class NativePort {
    constructor({connect,schedule=(ms,fn)=>setTimeout(fn,ms),cancel=clearTimeout,onLost=()=>{},credential=()=>null}){
        Object.assign(this,{connect,schedule,cancel,onLost,credential});
        this.port=null;this.pending=null;this.ready=null;this.opening=null;
    }
    _fail(code,notify=true){
        const p=this.port,q=this.pending;
        this.port=null;this.pending=null;this.ready=null;this.opening=null;
        if(q){this.cancel(q.timer);q.reject(Error(code));}
        if(p){p.onMessage.removeListener(p.message);p.onDisconnect.removeListener(p.disconnect);try{p.disconnectPort();}catch{}}
        if(notify)this.onLost(code);
    }
    _open(){
        if(this.port)return;
        const raw=this.connect(HOST);
        const p={onMessage:raw.onMessage,onDisconnect:raw.onDisconnect,
            post:v=>raw.postMessage(v),disconnectPort:()=>raw.disconnect()};
        p.message=v=>{
            if(this.port!==p)return;
            if(v?.v===1&&v.op==='error'){
                this._fail(ERRORS.has(v.code)?v.code:'DENIED');return;
            }
            const q=this.pending;
            if(!q||!q.validate(v)){this._fail('INVALID');return;}
            this.pending=null;this.cancel(q.timer);q.resolve(v);
        };
        p.disconnect=()=>{if(this.port===p)this._fail('UNAVAILABLE');};
        this.port=p;
        p.onMessage.addListener(p.message);p.onDisconnect.addListener(p.disconnect);
    }
    _request(frame,validate,ms){
        if(!this.port||this.pending)return Promise.reject(Error('BUSY'));
        return new Promise((resolve,reject)=>{
            const q={resolve,reject,validate,timer:null};
            this.pending=q;
            q.timer=this.schedule(ms,()=>{if(this.pending===q)this._fail('TIMEOUT');});
            try{this.port.post(frame);}catch{this._fail('UNAVAILABLE');}
        });
    }
    async ensure(){
        if(this.ready)return this.ready;
        if(this.opening)return this.opening;
        this._open();
        const p=this.port;
        const token=this.credential();
        if(token!==null&&(typeof token!=='string'||!(/^[a-f0-9]{64}$/).test(token))){this.close();throw Error('FORBIDDEN');}
        const frame=token===null?{v:1,op:'connect'}:{v:1,op:'connect',token};
        const opening=this._request(frame,v=>(exact(v,['v','op','minIntervalMs','maxActive'])||(exact(v,['v','op','minIntervalMs','maxActive','features'])&&Array.isArray(v.features)&&v.features.length===1&&v.features[0]==='match-v1'))&&
            v.v===1&&v.op==='connected'&&Number.isInteger(v.minIntervalMs)&&v.minIntervalMs>=500&&v.minIntervalMs<=5000&&
            Number.isInteger(v.maxActive)&&v.maxActive>=1&&v.maxActive<=32,10000).then(v=>{
            if(this.port!==p)throw Error('UNAVAILABLE');
            return this.ready={minIntervalMs:v.minIntervalMs,maxActive:v.maxActive,...(v.features?{features:[...v.features]}:{})};
        });
        this.opening=opening;
        try{return await opening;}finally{if(this.opening===opening)this.opening=null;}
    }
    async publish(data){
        await this.ensure();
        const result=await this._request({v:1,op:'snapshot',data},v=>exact(v,['v','op','accepted','seq'])&&
            v.v===1&&v.op==='accepted'&&v.accepted===true&&v.seq===data.seq,5000);
        return {accepted:true,seq:result.seq};
    }
    async pair(code){
        if(this.port||typeof code!=='string'||!(/^[a-f0-9]{32}$/).test(code))throw Error('FORBIDDEN');
        this._open();
        try{return await this._request({v:1,op:'pair',code},v=>exact(v,['v','op','token','expiresAt'])&&v.v===1&&v.op==='paired'&&typeof v.token==='string'&&/^[a-f0-9]{64}$/.test(v.token)&&Number.isSafeInteger(v.expiresAt)&&v.expiresAt>0,5000);}
        finally{this.close();}
    }
    close(){this._fail('CLOSED',false);}
}
