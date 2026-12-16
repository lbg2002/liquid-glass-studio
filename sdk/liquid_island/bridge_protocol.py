"""Cross-language proof contract, not a transport or a grant issuer."""
import hashlib
import hmac
import re

def proof(key,role,fields):
    if not isinstance(key,str) or not re.fullmatch(r"[a-f0-9]{64}",key) or role not in ("server","client"):
        raise ValueError("Invalid proof")
    names=("clientOwner","serverOwner","adapterId","profileRef","grantGeneration","challengeId","clientNonce","serverNonce")
    patterns=(r":[0-9]+\.[0-9]+",r":[0-9]+\.[0-9]+",r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}",r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}",r"[a-f0-9]{32}",r"[a-f0-9]{32}",r"[a-f0-9]{64}",r"[a-f0-9]{64}")
    values=[fields.get(n) for n in names]
    if any(not isinstance(v,str) or not re.fullmatch(p,v) for v,p in zip(values,patterns)):
        raise ValueError("Invalid proof field")
    return hmac.new(bytes.fromhex(key),"|".join(["LB1",role,*values]).encode("utf-8"),hashlib.sha256).hexdigest()

def equal(a,b):
    return isinstance(a,str) and isinstance(b,str) and bool(re.fullmatch(r"[a-f0-9]{64}",a)) and bool(re.fullmatch(r"[a-f0-9]{64}",b)) and hmac.compare_digest(a,b)
