import io,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sdk'))
from liquid_island.mcp_lite import Server,TOOLS,LIMIT
from liquid_island.policy import PolicyError
class Stub:
    def __init__(self):self.calls=[]
    def notify(self,**args):self.calls.append(args);return {'ok':True}
    def weather(self,**args):raise PolicyError('secret must not appear')
class Tests(unittest.TestCase):
    def setUp(self):self.stub=Stub();self.s=Server(self.stub)
    def req(self,method,params=None,id=1):
        return self.s.dispatch({'jsonrpc':'2.0','id':id,'method':method,'params':params or {}})
    def initialize(self,version='2025-11-25'):
        result=self.req('initialize',{'protocolVersion':version,'capabilities':{},'clientInfo':{}})
        self.assertEqual(result['result']['protocolVersion'],version)
        self.assertIsNone(self.s.dispatch({'jsonrpc':'2.0','method':'notifications/initialized'}))
    def test_lifecycle_and_scopes(self):
        self.assertEqual(self.req('tools/list')['error']['code'],-32002)
        self.initialize()
        self.assertEqual(len(self.req('tools/list')['result']['tools']),14)
        self.assertFalse({'grant','exec','revoke'}&set(TOOLS))
        self.assertTrue(self.req('tools/call',{'name':'notify','arguments':{'title':'test'}})['result']['structuredContent']['ok'])
        self.assertEqual(self.stub.calls,[{'title':'test','body':'','ttl':15}])
        self.assertNotIn('secret',json.dumps(self.req('tools/call',{'name':'weather'})))
    def test_validation(self):
        self.initialize()
        for args in ({'title':'a','ttl':True},{'title':'a','ttl':121},{'title':'a','token':'bad'},{'title':12},{}):
            self.assertTrue(self.req('tools/call',{'name':'notify','arguments':args})['result']['isError'])
        self.assertFalse(self.stub.calls)
    def test_error_classification(self):
        from liquid_island.client import IslandError
        self.initialize()
        def fail(**args):raise IslandError('private-token','RENDER_FAILED')
        self.stub.notify=fail
        r=self.req('tools/call',{'name':'notify','arguments':{'title':'ZCode 连接成功','ttl':15}})['result']
        self.assertTrue(r['isError'])
        self.assertEqual(json.loads(r['content'][0]['text'])['code'],'RENDER_FAILED')
        self.assertNotIn('private-token',json.dumps(r))
        denied=self.req('tools/call',{'name':'weather'})['result']
        self.assertEqual(json.loads(denied['content'][0]['text'])['code'],'PERMISSION_DENIED')
        invalid=self.req('tools/call',{'name':'notify','arguments':{'title':'a','ttl':True}})['result']
        self.assertEqual(json.loads(invalid['content'][0]['text'])['code'],'INVALID_ARGUMENTS')
    def test_choice_schema(self):
        self.initialize()
        tools=self.req('tools/list')['result']['tools']
        ask=next(x for x in tools if x['name']=='ask')
        self.assertEqual(ask['inputSchema']['properties']['options']['items']['required'],['id','label'])
        self.stub.ask=lambda **kw:{'ok':True,'options':kw['options']}
        choices=[{'id':'code','label':'编写代码'},{'id':'paper','label':'分析论文'},{'id':'cancel','label':'取消任务'}]
        response=self.req('tools/call',{'name':'ask','arguments':{'title':'接下来做什么？','mode':'choice','options':choices}})
        self.assertEqual(response['result']['structuredContent']['options'],choices)
        for mode in ('multi','form'):
            r=self.req('tools/call',{'name':'ask','arguments':{'title':'Demo','mode':mode,'options':choices}})
            self.assertEqual(r['result']['structuredContent']['options'],choices)
        for invalid in ([{'label':'a','value':'b'},{'label':'b','value':'c'}],['a','b'],[{'id':'a','label':'a'}]):
            self.assertTrue(self.req('tools/call',{'name':'ask','arguments':{'title':'test','mode':'choice','options':invalid}})['result']['isError'])
    def test_framing(self):
        out=io.BytesIO()
        self.s.run(io.BytesIO(b'{"jsonrpc":"2.0","jsonrpc":"2.0"}\n'+b'['+b'x'*LIMIT+b'\n'),out)
        self.assertEqual(json.loads(out.getvalue())['error']['code'],-32700)
    def test_legacy(self):
        self.initialize('2024-11-05')
        self.assertNotIn('structuredContent',self.req('tools/call',{'name':'notify','arguments':{'title':'hi'}})['result'])
if __name__=='__main__':unittest.main()
