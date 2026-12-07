"""Measure direct and compatible transports against the same isolated D-Bus fixture.
Reports timings; not a desktop power/latency acceptance test."""
import json,sys,time,subprocess,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sdk'))
from liquid_island.client import DirectTransport,CliTransport
server=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
try:
    direct=DirectTransport()
    for _ in range(40):
        try:direct.call(['capabilities']);break
        except Exception:time.sleep(.1)
    else:raise RuntimeError('fixture unavailable')
    out={}
    for name,transport in [('direct-gio',direct),('cli-compatible',CliTransport())]:
        times=[]
        for _ in range(20):
            start=time.perf_counter()
            result=transport.call(['capabilities'])
            assert result['api']['apiVersion']=='1.2'
            times.append((time.perf_counter()-start)*1000)
        out[name]={'medianMs':round(statistics.median(times),3),'p95Ms':round(sorted(times)[18],3),'samples':len(times)}
    print('LOCAL_TRANSPORT_BENCH '+json.dumps(out))
finally:
    server.terminate();server.wait(timeout=5)
