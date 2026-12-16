// One idle source for provider updates; urgent toasts may flush synchronously.
// No periodic timer; the owner cancels all pending work on disable/destroy.
export class RenderQueue {
    constructor({schedule,cancel,render}) {
        this._schedule=schedule;this._cancel=cancel;this._render=render;
        this._source=null;this._banners=new Set();this._epoch=0;
    }
    request(notifId=null) {
        if(notifId){
            this._banners.delete(notifId);
            this._banners.add(notifId);
        }
        if(this._source!==null)return;
        const epoch=++this._epoch;
        this._source=this._schedule(()=>{
            if(epoch!==this._epoch)return;
            this._source=null;
            this._drain();
        });
    }
    _drain(){
        const pending=[...this._banners];
        this._banners.clear();
        this._render(pending);
    }
    flush(){
        if(this._source===null)return false;
        const source=this._source;
        this._source=null;++this._epoch;
        this._cancel(source);
        this._drain();
        return true;
    }
    cancel(){
        ++this._epoch;
        if(this._source!==null)this._cancel(this._source);
        this._source=null;this._banners.clear();
    }
}
