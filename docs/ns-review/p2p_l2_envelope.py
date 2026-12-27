"""One-shot operator-mediated public invitation and AEAD-sealed fixture.
No raw PSK output, no network/file/clipboard access. Operator physically
compares challenge/response fingerprints on the two owned terminals.
"""
import base64
import hashlib
import os
import re
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey,X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from p2p_helper_ipc import mac,must
from p2p_l2_runtime import peer_wire,peer_from_wire

def encode(raw):return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
def decode(s):
    must(type(s) is str and 1<=len(s)<=1024 and bool(re.fullmatch(r"[A-Za-z0-9_-]+",s)),"CalibrationEnvelope")
    raw=base64.urlsafe_b64decode(s+"="*((-len(s))%4))
    must(encode(raw)==s,"CalibrationEnvelope")
    return raw
def fingerprint(s):
    return hashlib.sha256(decode(s)).hexdigest()[:16]
def invitation(local_mac):
    key=X25519PrivateKey.generate()
    raw=b"LC1"+key.public_key().public_bytes_raw()+os.urandom(16)+bytes.fromhex(mac(local_mac).replace(":",""))
    return key,encode(raw)
def parse_invitation(token):
    raw=decode(token)
    must(len(raw)==57 and raw.startswith(b"LC1"),"CalibrationEnvelope")
    peer=X25519PublicKey.from_public_bytes(raw[3:35])
    client=mac(":".join(f"{b:02x}" for b in raw[51:57]))
    return raw,peer,client
def _key(private,public,challenge):
    return HKDF(algorithm=hashes.SHA256(),length=32,salt=hashlib.sha256(challenge).digest(),
        info=b"liquidsend-l2-measurement-fixture-v1").derive(private.exchange(public))
def seal(token,peer):
    raw,client,_=parse_invitation(token)
    ephemeral=X25519PrivateKey.generate();pub=ephemeral.public_key().public_bytes_raw()
    nonce=os.urandom(12);header=b"LG1"+pub+nonce
    ciphertext=AESGCM(_key(ephemeral,client,raw)).encrypt(nonce,peer_wire(peer),raw+header)
    return encode(header+ciphertext)
def unseal(key,token,response):
    challenge,_,_=parse_invitation(token)
    must(key.public_key().public_bytes_raw()==challenge[3:35],"CalibrationEnvelope")
    raw=decode(response)
    must(63<=len(raw)<=600 and raw.startswith(b"LG1"),"CalibrationEnvelope")
    public=X25519PublicKey.from_public_bytes(raw[3:35]);nonce=raw[35:47]
    try:return peer_from_wire(AESGCM(_key(key,public,challenge)).decrypt(nonce,raw[47:],challenge+raw[:47]))
    except Exception:raise ValueError("CalibrationEnvelope") from None
