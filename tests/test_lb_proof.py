import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"sdk"))
from liquid_island.bridge_protocol import proof,equal
f=dict(clientOwner=":1.42",serverOwner=":1.7",adapterId="browser.chrome",profileRef="p01",grantGeneration="a"*32,challengeId="b"*32,clientNonce="c"*64,serverNonce="d"*64)
k=bytes(range(32)).hex()
a="2debcb227ebc20a1721a1ce8c844e110d4f36c74c7359dd2838e9070f4f49362"
assert proof(k,"server",f)==a
assert proof(k,"client",f)=="c48a49cf000788dde37f9873ce297663723465b08df75934e4f84c17391d5541"
assert not equal(a,proof(k,"server",dict(f,clientOwner=":1.43")))
assert not equal(a,proof(k,"server",dict(f,clientNonce="e"*64)))
print("LB_PYTHON_PROOF_OK")
