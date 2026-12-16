// Only trusted code supplies a verified, canonical local path from the
// existing XDG download observer. This helper does not authorize file I/O.
import GLib from 'gi://GLib';
import {HEX32,HEX64} from './protocol.js';
const utf8=s=>new TextEncoder().encode(s);
const bytes=s=>Uint8Array.from(s.match(/../g),v=>parseInt(v,16));
const hmac=(key,text)=>GLib.compute_hmac_for_data(GLib.ChecksumType.SHA256,bytes(key),utf8(text));
function canonical(path){
    return typeof path==='string'&&path.startsWith('/')&&path.length<=4096&&
        !/[\u0000-\u001f\u007f\ud800-\udfff]/u.test(path)&&
        path.split('/').slice(1).every(p=>p&&p!=='.'&&p!=='..');
}
export function deriveMatchKey(key,sessionId){
    if(typeof key!=='string'||!HEX64.test(key)||typeof sessionId!=='string'||!HEX32.test(sessionId))throw Error('INVALID');
    return hmac(key,'LB1-match|'+sessionId);
}
export function localMatchTag(key,root,path){
    if(typeof key!=='string'||!HEX64.test(key)||!canonical(root)||!canonical(path)||
        !path.startsWith(root+'/')||path.slice(root.length+1).includes('/'))return null;
    // Exact UTF-8 bytes, not basename, Unicode normalization or case folding.
    return hmac(key,path);
}
