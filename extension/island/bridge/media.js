// Pure MPRIS authority and position policy. Missing capabilities fail closed.
const BOOLS={CanControl:'canControl',CanPlay:'canPlay',CanPause:'canPause',CanGoNext:'canNext',CanGoPrevious:'canPrevious',CanSeek:'canSeek',CanRaise:'canRaise'};
// Track only the known fields that can affect presentation or capability.
const PLAYER_FIELDS=new Set([...Object.keys(BOOLS),'Rate','PlaybackStatus','Metadata','Position']);
const ROOT_FIELDS=new Set(['Identity','DesktopEntry','CanRaise']);
export class InitialMediaProperties {
    constructor(root=false){this.fields=root?ROOT_FIELDS:PLAYER_FIELDS;this.touched=new Set();this.done=false;}
    note(changed={},invalidated=[]){
        if(this.done)return;
        for(const key of [...Object.keys(changed),...invalidated])if(this.fields.has(key))this.touched.add(key);
        if(this.touched.has('Metadata')||this.touched.has('PlaybackStatus')||this.touched.has('Rate'))this.touched.add('Position');
    }
    merge(props){
        this.done=true;const safe={};
        for(const key of this.fields)if(!this.touched.has(key)&&Object.hasOwn(props,key))safe[key]=props[key];
        this.touched.clear();return safe;
    }
}
export function updateRoot(rec,props={},invalidated=[]){
    for(const [key,field] of [['Identity','identity'],['DesktopEntry','desktopEntry'],['CanRaise','canRaise']]){
        if(invalidated.includes(key))rec[field]=key==='CanRaise'?false:'';
        if(typeof props[key]===(key==='CanRaise'?'boolean':'string'))rec[field]=props[key];
    }
}
export function estimatePosition(rec,now){
    const base=Number.isFinite(rec.positionMs)?rec.positionMs:0;
    const rate=Number.isFinite(rec.rate)?rec.rate:1;
    const anchor=rec.positionAnchorMs??rec.updatedAtMs;
    const pos=base+(rec.playing&&Number.isFinite(anchor)&&anchor>=0?Math.max(0,now-anchor)*rate:0);
    return Math.max(0,rec.durationMs>0?Math.min(rec.durationMs,pos):pos);
}
export function updateMedia(rec,props={},invalidated=[],now,wallNow=now){
    const wasPlaying=rec.playing,oldTrack=rec.trackId,oldRate=rec.rate;
    const anchor=estimatePosition(rec,now);
    for(const [key,local] of Object.entries(BOOLS)){
        if(invalidated.includes(key))rec[local]=false;
        if(typeof props[key]==='boolean')rec[local]=props[key];
    }
    if(invalidated.includes('Rate'))rec.rate=0;
    if(Object.hasOwn(props,'Rate'))rec.rate=typeof props.Rate==='number'&&Number.isFinite(props.Rate)&&Math.abs(props.Rate)<=32?props.Rate:0;
    if(invalidated.includes('PlaybackStatus'))rec.playing=false;
    if(typeof props.PlaybackStatus==='string')rec.playing=props.PlaybackStatus==='Playing';
    if(invalidated.includes('Metadata')){rec.trackId='';rec.title='';rec.artist='';rec.artUrl='';rec.url='';rec.durationMs=0;}
    if(Object.hasOwn(props,'Metadata')){
        const md=props.Metadata??{};
        rec.trackId=typeof md['mpris:trackid']==='string'?md['mpris:trackid']:'';
        rec.title=typeof md['xesam:title']==='string'?md['xesam:title'].trim():'';
        const a=md['xesam:artist'];rec.artist=Array.isArray(a)?a.filter(x=>typeof x==='string').join(' / '):typeof a==='string'?a:'';
        rec.artUrl=typeof md['mpris:artUrl']==='string'?md['mpris:artUrl']:'';
        rec.url=typeof md['xesam:url']==='string'?md['xesam:url']:'';
        const album=md['xesam:album'];rec.album=typeof album==='string'?album:'';
        const n=md['mpris:length'];rec.durationMs=Number.isFinite(n)&&n>0?Math.round(n/1000):0;
    }
    const trackChanged=oldTrack!==rec.trackId;
    const pos=props.Position;
    rec.positionMs=typeof pos==='number'&&Number.isFinite(pos)&&pos>=0?Math.round(pos/1000):trackChanged?0:anchor;
    rec.positionAnchorMs=now;
    rec.updatedAtMs=wallNow;
    return {trackChanged,refresh:!Number.isFinite(pos)&&(trackChanged||wasPlaying!==rec.playing||oldRate!==rec.rate||invalidated.includes('Position'))};
}
export function permits(rec,method,owner,track){
    if(!rec||!rec.owner||rec.owner!==owner)return false;
    if(method==='Raise')return rec.canRaise===true;
    if(rec.canControl!==true)return false;
    if(method==='PlayPause')return rec.playing?rec.canPause===true:rec.canPlay===true;
    if(method==='Next')return rec.canNext===true;
    if(method==='Previous')return rec.canPrevious===true;
    if(method==='Seek'||method==='SetPosition')return rec.canSeek===true&&typeof track==='string'&&track===rec.trackId&&track.startsWith('/')&&track!=='/org/mpris/MediaPlayer2/TrackList/NoTrack';
    return false;
}
