// Exact, short-lived, local-only matching. No I/O, no filename heuristics.
// A match is a presentation decision, never permission to open/control files.
import {localMatchTag} from './matchTag.js';
const WINDOW=10000;
export function arbitrate(entries,files){
    const pairs=new Map(),counts=new Map();
    // Bound work and fail closed if more than four sessions or 64 observations.
    const sessions=new Set(entries.filter(e=>e.record.matchKey&&e.record.matchTag).map(e=>e.record.matchSession));
    if(sessions.size>4||files.length>64)return pairs;
    const candidates=new Map(),tags=new Map();
    for(const e of entries){
        const r=e.record;
        if(!r.matchKey||!r.matchTag||!r.matchSession)continue;
        const matches=[];
        for(const file of files){
            if(Math.abs(file.at-e.at)>WINDOW)continue;
            const cacheKey=r.matchSession+'\0'+file.id;
            if(!tags.has(cacheKey))tags.set(cacheKey,localMatchTag(r.matchKey,file.root,file.path));
            if(tags.get(cacheKey)!==r.matchTag)continue;
            matches.push(file.id);counts.set(file.id,(counts.get(file.id)??0)+1);
        }
        candidates.set(e.key,matches);
    }
    for(const [key,ids] of candidates)if(ids.length===1&&counts.get(ids[0])===1)pairs.set(key,ids[0]);
    return pairs;
}
