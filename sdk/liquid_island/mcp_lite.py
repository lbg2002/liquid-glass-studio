"""Experimental bounded stdio-only MCP adapter.
Reuses AgentSession authorization and validators; no FastMCP, HTTP or network.
Requests are served sequentially; bounded waits, no concurrent cancellation.
"""
import json
import math
import sys
from .client import AgentSession, DirectTransport, IslandError, SAFE_ERRORS
from .policy import PolicyError

VERSIONS=('2024-11-05','2025-03-26','2025-06-18','2025-11-25')
LIMIT=65536
MISSING=object()
def field(kind,default=MISSING,**constraints):
    out={'type':kind,**constraints}
    if default is not MISSING:out['default']=default
    return out
def text(max_length,default=MISSING):return field('string',default,maxLength=max_length)
def ttl(default):return field('integer',default,minimum=1,maximum=120)
def progress():return field(['number','null'],None,minimum=0,maximum=1)
HANDLE=text(64)
TOOLS={
    'capabilities':('capabilities','Discover granted local capabilities.',{}),
    'weather':('weather','Read cached weather.',{'period':field('string','current',enum=['current','hourly','weekly'])}),
    'refresh_weather':('refresh_weather','Request weather refresh.',{}),
    'notify':('notify','Display a local notification.',{'title':text(160),'body':text(500,''),'ttl':ttl(15)}),
    'activity_create':('activity','Create a task; omit progress if unknown.',{'title':text(160),'progress':progress(),'ttl':ttl(120)}),
    'activity_update':('update','Update own task; omitted progress is unchanged.',{'handle':HANDLE,'progress':progress(),'subtitle':text(240,''),'ttl':ttl(120)}),
    'activity_finish':('finish','Finish own task.',{'handle':HANDLE,'title':text(160)}),
    'card_show':('card','Show a bounded native card; buttons require interact scope.',{'title':text(160),'components':field('array',minItems=1,maxItems=8,items={'type':'object'}),'body':text(240,''),'color':text(7,'#8EDBFF'),'ttl':ttl(120)}),
    'ask':('ask','Ask a question. For choice, multi (select several) or form (short non-secret text fields) use options=[{"id":"code","label":"编写代码"},{"id":"paper","label":"分析论文"}]; pass the returned handle to result (wait_seconds 0–5). Never choose for user. Returns handle, not consent.',{'title':text(80),'mode':field('string','confirm',enum=['confirm','choice','multi','form','input','approve']),'body':text(240,''),'options':field(['array','null'],None,minItems=2,maxItems=3,items={'type':'object','properties':{'id':field('string',minLength=1,maxLength=48,pattern='^[A-Za-z0-9][A-Za-z0-9_.-]*$'),'label':field('string',minLength=1,maxLength=32)},'required':['id','label'],'additionalProperties':False}),'placeholder':text(80,''),'ttl':ttl(120)}),
    'result':('result','Read own response using the handle returned by ask/card_show. wait_seconds 0–5; while pending wait again. Never substitute an answer.',{'handle':HANDLE,'wait_seconds':field('number',0,minimum=0,maximum=5)}),
    'clear':('clear','Clear own activity.',{'handle':HANDLE}),
    'config_get':('config_get','Read allowlisted appearance setting.',{'key':text(80)}),
    'config_set':('config_set','Change allowlisted appearance setting; preview by default.',{'key':text(80),'value':field(['string','boolean','number']),'dry_run':field('boolean',True)}),
    'island_view':('view','Expand or collapse the island.',{'mode':field('string',enum=['expand','collapse'])}),
}
def schema(props):
    return {'type':'object','properties':props,'required':[k for k,v in props.items() if 'default' not in v],'additionalProperties':False}
def valid(value,spec):
    kinds=spec['type'];kinds=[kinds] if isinstance(kinds,str) else kinds
    kind={str:'string',bool:'boolean',int:'integer',float:'number',list:'array',dict:'object',type(None):'null'}.get(type(value))
    if kind not in kinds and not (kind=='integer' and 'number' in kinds):return False
    if 'enum' in spec and value not in spec['enum']:return False
    if kind in ('integer','number'):
        try:
            if not math.isfinite(value) or value<spec.get('minimum',-math.inf) or value>spec.get('maximum',math.inf):return False
        except OverflowError:return False
    if kind=='string':
        if not spec.get('minLength',0)<=len(value)<=spec.get('maxLength',4096):return False
        if 'pattern' in spec:
            import re
            if re.fullmatch(spec['pattern'],value) is None:return False
    if kind=='object' and 'properties' in spec:
        props=spec['properties']
        if set(spec.get('required',[]))-set(value) or (spec.get('additionalProperties') is False and set(value)-set(props)):return False
        if not all(valid(v,props[k]) for k,v in value.items() if k in props):return False
    if kind=='array':
        if not spec.get('minItems',0)<=len(value)<=spec.get('maxItems',64):return False
        if not all(valid(v,spec.get('items',{'type':'object'})) for v in value):return False
    return True
def args_for(props,args):
    if not isinstance(args,dict) or set(args)-set(props):raise ValueError('Unknown tool arguments')
    result={}
    for k,spec in props.items():
        if k not in args and 'default' not in spec:raise ValueError('Required tool argument missing')
        value=args[k] if k in args else spec['default']
        if not valid(value,spec):raise ValueError('Invalid tool argument')
        result[k]=value
    return result

def decode(raw):
    def pairs(items):
        obj={}
        for k,v in items:
            if k in obj:raise ValueError('Duplicate key')
            obj[k]=v
        return obj
    def constant(_):raise ValueError('Nonfinite number')
    return json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=constant)
class Server:
    def __init__(self,session):
        self.session=session;self.version=None;self.ready=False
    def response(self,id,result):return {'jsonrpc':'2.0','id':id,'result':result}
    def error(self,id,code,message):return {'jsonrpc':'2.0','id':id,'error':{'code':code,'message':message}}
    def tool_result(self,result,error=False):
        body={'content':[{'type':'text','text':json.dumps(result,ensure_ascii=False,allow_nan=False)}],'isError':error}
        if self.version in ('2025-06-18','2025-11-25') and not error:body['structuredContent']=result
        return body
    def dispatch(self,msg):
        if not isinstance(msg,dict) or msg.get('jsonrpc')!='2.0' or not isinstance(msg.get('method'),str):
            return self.error(None,-32600,'Invalid request')
        has_id='id' in msg;id=msg.get('id');method=msg['method'];params=msg.get('params',{})
        if has_id and type(id) not in (str,int):return self.error(None,-32600,'Invalid request ID')
        if not has_id:
            if method=='notifications/initialized' and self.version:self.ready=True
            # No response to notifications; cancellation is best effort and
            # requests have bounded duration, served sequentially.
            return None
        if not isinstance(params,dict):return self.error(id,-32602,'Invalid params')
        if method=='initialize':
            if self.version or not isinstance(params.get('protocolVersion'),str) or not isinstance(params.get('capabilities'),dict) or not isinstance(params.get('clientInfo'),dict):
                return self.error(id,-32602,'Invalid initialization')
            version=params['protocolVersion'];self.version=version if version in VERSIONS else VERSIONS[-1]
            return self.response(id,{'protocolVersion':self.version,'capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'Liquid Island Lite','version':'3.0.1'}})
        if method=='ping':return self.response(id,{})
        if not self.ready:return self.error(id,-32002,'Server not initialized')
        if method=='tools/list':
            return self.response(id,{'tools':[{'name':name,'description':desc,'inputSchema':schema(props)} for name,(_,desc,props) in TOOLS.items()]})
        if method!='tools/call':return self.error(id,-32601,'Method not found')
        name=params.get('name')
        if not isinstance(name,str) or name not in TOOLS:return self.error(id,-32602,'Unknown tool')
        target,_,props=TOOLS[name]
        try:
            args=args_for(props,params.get('arguments',{}))
            result=getattr(self.session,target)(**args)
            return self.response(id,self.tool_result(result))
        except PolicyError:
            return self.response(id,self.tool_result({'ok':False,'code':'PERMISSION_DENIED','error':'Grant missing, expired, replaced or insufficient'},True))
        except IslandError as exc:
            code=exc.code if exc.code in SAFE_ERRORS else 'LOCAL_INTERFACE'
            return self.response(id,self.tool_result({'ok':False,'code':code,'error':SAFE_ERRORS[code]},True))
        except (ValueError,TypeError,OverflowError):
            return self.response(id,self.tool_result({'ok':False,'code':'INVALID_ARGUMENTS','error':'Invalid tool arguments; consult tools/list'},True))
        except Exception:
            return self.response(id,self.tool_result({'ok':False,'error':'Local interface failed'},True))
    def run(self,source,sink):
        while True:
            raw=source.readline(LIMIT+1)
            if not raw:return
            if len(raw)>LIMIT or not raw.endswith(b'\n'):
                # Fail closed rather than buffer an unbounded input frame.
                return
            try:response=self.dispatch(decode(raw))
            except (ValueError,UnicodeError,RecursionError):response=self.error(None,-32700,'Parse error')
            if response is not None:
                encoded=json.dumps(response,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')+b'\n'
                if len(encoded)>LIMIT:encoded=json.dumps(self.error(response.get('id'),-32603,'Response too large')).encode()+b'\n'
                sink.write(encoded);sink.flush()
def serve(profile):
    session=AgentSession(profile,transport=DirectTransport())
    with session.monitor.session(profile,session.generation):
        try:Server(session).run(sys.stdin.buffer,sys.stdout.buffer)
        except BrokenPipeError:pass
        finally:session.close()
