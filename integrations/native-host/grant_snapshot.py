"""Private, short-lived grant reader for the trusted Shell adapter.

No write, pairing, networking or public CLI integration. Stdout is a private
child pipe; never print this output into diagnostics or a terminal.
"""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"sdk"))
from liquid_island.bridge_policy import BridgeGrantStore,ALLOWED
from liquid_island.policy import PolicyError

def main():
    adapters=sys.argv[1:]
    if not adapters or len(adapters)>len(ALLOWED) or len(set(adapters))!=len(adapters) or any(a not in ALLOWED for a in adapters):
        return 2
    try:
        data=BridgeGrantStore().snapshot_local(adapters)
        payload=json.dumps({"v":1,"grants":data},separators=(",",":"),ensure_ascii=True)
        if len(payload.encode("utf-8"))>16384:return 2
        sys.stdout.write(payload)
        return 0
    except (PolicyError,OSError,ValueError,TypeError):
        return 2

if __name__=="__main__":sys.exit(main())
