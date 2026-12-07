"""Measure actual MCP process RSS and CPU while idle, without GNOME rendering."""
import asyncio,json,os,subprocess,sys,tempfile,time
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).resolve().parents[1]
def process_stats(pid):
    proc=Path('/proc')/str(pid)
    stat=(proc/'stat').read_text().rsplit(')',1)[1].split()
    ticks=int(stat[11])+int(stat[12])
    rss=next(int(line.split()[1]) for line in (proc/'status').read_text().splitlines() if line.startswith('VmRSS:'))
    try:pss=next(int(line.split()[1]) for line in (proc/'smaps_rollup').read_text().splitlines() if line.startswith('Pss:'))
    except (OSError,StopIteration):pss=None
    return ticks,rss,pss
async def main():
    with tempfile.TemporaryDirectory() as tmp:
        env=dict(os.environ,XDG_CONFIG_HOME=tmp)
        admin=[sys.executable,str(ROOT/'bin/liquid-agent')]
        subprocess.run(admin+['grant','bench','--scope','display'],env=env,check=True,capture_output=True)
        # Wrapper writes its own pid before replacing itself with the actual MCP executable.
        pidfile=Path(tmp)/'pid'
        wrapper=Path(tmp)/'launch.py'
        wrapper.write_text('import os,sys\nfrom pathlib import Path\nPath(sys.argv[1]).write_text(str(os.getpid()))\nos.execv(sys.executable,[sys.executable,*sys.argv[2:]])\n')
        args=[str(wrapper),str(pidfile),str(ROOT/'bin/liquid-agent'),os.environ.get('LIQUID_TEST_MCP_MODE','serve'),'--profile','bench']
        params=StdioServerParameters(command=sys.executable,args=args,env=env)
        async with stdio_client(params) as (reader,writer):
            async with ClientSession(reader,writer) as session:
                await session.initialize()
                await session.list_tools()
                pid=int(pidfile.read_text())
                await asyncio.sleep(.5)
                start=time.monotonic();t0,r0,p0=process_stats(pid)
                await asyncio.sleep(5)
                t1,r1,p1=process_stats(pid);elapsed=time.monotonic()-start
                out={'mode':os.environ.get('LIQUID_TEST_MCP_MODE','serve'),'rssMiB':round(max(r0,r1)/1024,2),'pssMiB':round(max(p0,p1)/1024,2) if p0 is not None and p1 is not None else None,'idleCpuPercentOneCore':round(100*(t1-t0)/os.sysconf('SC_CLK_TCK')/elapsed,3),'sampleSeconds':round(elapsed,2)}
                print('MCP_IDLE_BENCH '+json.dumps(out))
        # No background process should survive a normal stdio shutdown.
        assert not (Path('/proc')/str(pid)).exists(),'MCP child survived stdio shutdown'
asyncio.run(main())
