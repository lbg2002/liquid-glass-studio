"""Actual MCP stdio negotiation + local CLI/D-Bus fixture; no GNOME UI."""
import asyncio,json,os,subprocess,sys,tempfile,time
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).resolve().parents[1]
async def main():
    with tempfile.TemporaryDirectory() as directory:
        env=dict(os.environ,XDG_CONFIG_HOME=directory)
        admin=[sys.executable,str(ROOT/'bin'/'liquid-agent')]
        subprocess.run(admin+['grant','qa','--scope','display','--scope','interact'],env=env,check=True,capture_output=True)
        fixture=subprocess.Popen(['gjs','-m',str(ROOT/'tests'/'agent_dbus_fixture.js')])
        try:
            for _ in range(40):
                r=subprocess.run(['/usr/bin/python3',str(ROOT/'bin'/'liquid-ctl'),'capabilities'],capture_output=True,timeout=5)
                if r.returncode==0:break
                await asyncio.sleep(.1)
            else:raise RuntimeError('D-Bus fixture unavailable')
            server=StdioServerParameters(command=sys.executable,args=[str(ROOT/'bin'/'liquid-agent'),os.environ.get('LIQUID_TEST_MCP_MODE','serve'),'--profile','qa'],env=env)
            async with stdio_client(server) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    tools=await session.list_tools()
                    names={t.name for t in tools.tools}
                    assert {'notify','ask','result','config_set','capabilities'}<=names
                    assert not {'grant','revoke','exec','shell'}&names
                    caps=await session.call_tool('capabilities',{})
                    assert not caps.isError,caps
                    def data(r):
                        assert not r.isError,r
                        if r.structuredContent is not None:return r.structuredContent
                        return json.loads(r.content[0].text)
                    assert 'display' in data(caps)['scopes']
                    assert data(caps)['transport']=='direct-gio'
                    monitor=json.loads(subprocess.check_output(admin+['status'],env=env))
                    assert monitor['sessions'][0]['profile']=='qa' and monitor['sessions'][0]['authorized']
                    a=data(await session.call_tool('notify',{'title':'ZCode 连接成功','body':'MCP 通信测试','ttl':15}))
                    assert 'handle' in a and 'token' not in a
                    denied=await session.call_tool('config_set',{'key':'island-idle-style','value':'weather','dry_run':False})
                    assert denied.isError
                    await asyncio.sleep(.6)
                    b=data(await session.call_tool('ask',{'title':'Confirm?','ttl':1}))
                    assert 'handle' in b
                    # A second independent stdio session on the same profile
                    # must never read or clear another session's opaque handle.
                    async with stdio_client(server) as (r2,w2):
                        async with ClientSession(r2,w2) as second:
                            await second.initialize()
                            for tool in ('result','clear'):
                                refused=await second.call_tool(tool,{'handle':b['handle']})
                                assert refused.isError,refused
                    r=data(await session.call_tool('result',{'handle':b['handle'],'wait_seconds':3}))
                    assert r['status']=='timed_out',r
                    await asyncio.sleep(.6)
                    choice=data(await session.call_tool('ask',{'title':'接下来做什么？','mode':'choice','options':[{'id':'code','label':'编写代码'},{'id':'paper','label':'分析论文'},{'id':'cancel','label':'取消任务'}],'ttl':15}))
                    selected=data(await session.call_tool('result',{'handle':choice['handle'],'wait_seconds':5}))
                    assert selected['status']=='answered' and selected['action']=='paper',selected
                    await asyncio.sleep(.6)
                    ongoing=data(await session.call_tool('activity_create',{'title':'cleanup on exit','ttl':120}))
                    assert 'handle' in ongoing
                    subprocess.run(admin+['revoke','qa'],env=env,check=True,capture_output=True)
                    assert (await session.call_tool('notify',{'title':'Revoked'})).isError
                    monitor=json.loads(subprocess.check_output(admin+['status'],env=env))
                    assert not monitor['sessions'][0]['authorized']
                    assert any(e['operation']=='notify' and e['outcome']=='denied' for e in monitor['events'])
            remaining=json.loads(subprocess.check_output(['/usr/bin/python3',str(ROOT/'bin'/'liquid-ctl'),'activity','list'],env=env))
            assert not any(x.get('title')=='cleanup on exit' for x in remaining['activities']),remaining
            print('AGENT_MCP_STDIO_OK')
        finally:
            fixture.terminate();fixture.wait(timeout=5)
asyncio.run(main())
