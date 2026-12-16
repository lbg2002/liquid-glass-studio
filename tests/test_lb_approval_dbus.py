"""Actual production SDK and isolated D-Bus; fixture simulates UI clicks only."""
import sys,time,tempfile,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island import GrantStore,IslandError
from liquid_island.client import DirectTransport
from liquid_island.approval import ApprovalIntent,ApprovalRelay
server=subprocess.Popen(["gjs","-m",str(ROOT/"tests/agent_dbus_fixture.js"),"--approval"])
try:
    transport=DirectTransport()
    for _ in range(50):
        try:transport.call(["capabilities"]);break
        except IslandError:time.sleep(.1)
    else:raise AssertionError("Service unavailable")
    with tempfile.TemporaryDirectory() as d:
        store=GrantStore(Path(d)/"grants")
        store.grant("intentos",["interact"])
        for choice in ("approve","deny"):
            intent=ApprovalIntent("fixture-"+choice,1,"a"*64,"Broker fixture "+choice,"Review only")
            with ApprovalRelay(store=store,transport=transport) as relay:
                relay.start(intent,ttl=8)
                result=relay.poll(intent,wait_seconds=3)
                assert result["approved"] is (choice=="approve"),result
                assert result["status"]==("approved" if choice=="approve" else "denied"),result
                assert result["digest"]==intent.digest
                assert not relay.poll(intent)["approved"]
        intent=ApprovalIntent("revoke",1,"b"*64,"Broker fixture approve","Review only")
        with ApprovalRelay(store=store,transport=transport) as relay:
            relay.start(intent,ttl=8)
            store.revoke("intentos")
            assert not relay.poll(intent,wait_seconds=1)["approved"]
    print("LB_APPROVAL_DBUS_OK")
finally:
    server.terminate();server.wait(timeout=5)
