import GLib from 'gi://GLib';
import {HEX64,proofInput} from './protocol.js';

export function bridgeProof(key,role,fields){
    if(typeof key!=='string'||!HEX64.test(key))throw Error('Invalid proof key');
    const bytes=Uint8Array.from(key.match(/../g),v=>parseInt(v,16));
    const data=new TextEncoder().encode(proofInput(role,fields));
    return GLib.compute_hmac_for_data(GLib.ChecksumType.SHA256,bytes,data);
}
