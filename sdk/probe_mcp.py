"""Owner-initiated local MCP self-test (no mutation or host process launch)."""
import asyncio,json,sys,os
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).resolve().parents[1]
async def probe(profile):
    env=dict(os.environ);env.pop('LIQUID_ACTIVITY_TOKEN',None)
    params=StdioServerParameters(command=sys.executable,args=[str(ROOT/'bin/liquid-agent'),'serve','--profile',profile],env=env)
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            tools=await session.list_tools()
            r=await session.call_tool('capabilities',{})
            if r.isError:raise RuntimeError('Capability test failed')
            result=r.structuredContent if r.structuredContent is not None else json.loads(r.content[0].text)
            return {'ok':True,'profile':profile,'toolCount':len(tools.tools),'apiVersion':result.get('apiVersion'),
                    'transport':result.get('transport'),'hostVerified':False}
if __name__=='__main__':
    print(json.dumps(asyncio.run(asyncio.wait_for(probe(sys.argv[1]),15))))
