"""Bounded Native Messaging frames and a read-only authenticated Island client.

This module is not an installed Host or pairing authority. The future launcher
must verify the browser origin, component manifest, local pairing and policy.
No network, shell commands, arbitrary RPC or automatic retry.
"""
import json
import math
import re
import secrets
import struct
import time

from gi.repository import Gio, GLib
from liquid_island.bridge_protocol import proof,equal
from liquid_island.browser_pairing import FIREFOX_ID
from match_path import match_key,match_tag

MAX_FRAME=16384
HEADER=struct.Struct("=I")
BUS="io.github.lbg2002.LiquidShell"
PATH="/io/github/lbg2002/LiquidShell/Island"
IFACE=BUS+".Island"
APPS={"browser.chrome":"google-chrome.desktop","browser.chromium":"chromium.desktop","browser.edge":"microsoft-edge.desktop","browser.firefox":"firefox.desktop"}
HEX32=re.compile(r"[a-f0-9]{32}\Z")
ORIGIN=re.compile(r"chrome-extension://[a-p]{32}/\Z")
SAFE=(1<<53)-1
STATES={"queued","running","paused","interrupted","completed","failed","cancelled"}
TERMINAL={"completed","failed","cancelled"}
ERRORS={"NETWORK","IO","NO_SPACE","ACCESS","INTERRUPTED","SOURCE","UNKNOWN"}

class TransportError(Exception):
    """Only stable, non-sensitive error codes."""

def origin_allowed(argv,allowed_origin):
    return (isinstance(allowed_origin,str) and (allowed_origin==FIREFOX_ID or bool(ORIGIN.fullmatch(allowed_origin)))
            and isinstance(argv,(list,tuple)) and len(argv)==1 and argv[0]==allowed_origin)

def _unique(pairs):
    d={}
    for key,value in pairs:
        if key in d or key in ("__proto__","prototype","constructor"):
            raise TransportError("INVALID")
        d[key]=value
    return d

def _constant(_):
    raise TransportError("INVALID")

def _bounded(value,depth=0):
    if depth>6:raise TransportError("INVALID")
    if isinstance(value,dict):
        if len(value)>64:raise TransportError("INVALID")
        for k,v in value.items():
            k.encode("utf-8","strict")
            _bounded(v,depth+1)
    elif isinstance(value,list):
        if len(value)>128:raise TransportError("INVALID")
        for v in value:_bounded(v,depth+1)
    elif isinstance(value,str):
        value.encode("utf-8","strict")
    elif isinstance(value,float) and not math.isfinite(value):
        raise TransportError("INVALID")

def decode(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_FRAME:
        raise TransportError("TOO_LARGE")
    try:
        obj=json.loads(raw.decode("utf-8","strict"),object_pairs_hook=_unique,parse_constant=_constant)
        _bounded(obj)
    except (UnicodeError,ValueError,RecursionError,TypeError) as exc:
        raise TransportError("INVALID") from exc
    if not isinstance(obj,dict):raise TransportError("INVALID")
    return obj

def encode(obj):
    try:
        _bounded(obj)
        raw=json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
    except (UnicodeError,ValueError,TypeError,RecursionError) as exc:
        raise TransportError("INVALID") from exc
    if not 0<len(raw)<=MAX_FRAME:raise TransportError("TOO_LARGE")
    return raw

def _read_exact(stream,n,allow_eof=False):
    buf=bytearray()
    while len(buf)<n:
        chunk=stream.read(n-len(buf))
        if not chunk:
            if allow_eof and not buf:return None
            raise TransportError("TRUNCATED")
        if len(chunk)>n-len(buf):raise TransportError("INVALID")
        buf.extend(chunk)
    return bytes(buf)

def read_frame(stream):
    prefix=_read_exact(stream,HEADER.size,True)
    if prefix is None:return None
    length,=HEADER.unpack(prefix)
    if not 0<length<=MAX_FRAME:raise TransportError("TOO_LARGE")
    return decode(_read_exact(stream,length))

def write_frame(stream,obj):
    data=encode(obj)
    pending=memoryview(HEADER.pack(len(data))+data)
    while pending:
        n=stream.write(pending)
        if not isinstance(n,int) or n<=0 or n>len(pending):raise TransportError("WRITE_FAILED")
        pending=pending[n:]
    stream.flush()

def integer(value,lo=0,hi=SAFE):
    return type(value) is int and lo<=value<=hi

def snapshot_fields(value):
    # Accept only browser-normalized numeric data and opaque task identity.
    # No browser file name, path, URL, window or operation can cross this layer.
    if not isinstance(value,dict) or set(value)!={"activityId","seq","state","progress","error"}:
        raise TransportError("INVALID")
    identity=value["activityId"]
    if not isinstance(identity,str) or not re.fullmatch(r"d\.[0-9]{1,16}\.[0-9]{1,16}",identity):
        raise TransportError("INVALID")
    if not integer(value["seq"],1) or not isinstance(value["state"],str) or value["state"] not in STATES:
        raise TransportError("INVALID")
    p=value["progress"]
    if p is not None:
        if not isinstance(p,dict) or set(p)!={"unit","done","total","ratePerSec","rateSource","etaMs","etaSource"} or p["unit"]!="bytes":
            raise TransportError("INVALID")
        if p["done"] is not None and not integer(p["done"]):raise TransportError("INVALID")
        if p["total"] is not None and (not integer(p["total"],1) or p["done"] is None or p["done"]>p["total"]):
            raise TransportError("INVALID")
        for number,source,allowed in (("ratePerSec","rateSource",("sample",)),("etaMs","etaSource",("browser","derived"))):
            n=p[number]
            if n is None:
                if p[source] is not None:raise TransportError("INVALID")
            elif type(n) not in (float,int) or not 0<=n<=SAFE or not math.isfinite(n) or p[source] not in allowed:
                raise TransportError("INVALID")
        if value["state"]!="running" and (p["ratePerSec"] is not None or p["etaMs"] is not None):
            raise TransportError("INVALID")
    e=value["error"]
    if e is not None and (not isinstance(e,dict) or set(e)!={"code","retryable"} or not isinstance(e["code"],str) or e["code"] not in ERRORS or type(e["retryable"]) is not bool):
        raise TransportError("INVALID")
    if value["state"]=="failed" and e is None:raise TransportError("INVALID")
    return {**value,"progress":dict(p) if p is not None else None,"error":dict(e) if e is not None else None}

class ReadOnlyClient:
    def __init__(self,connection,grant):
        self.bus=connection
        self.grant=grant
        self.owner=None
        self.session=None
        self.closed=False
        self.features=[]
        self._match_key=None
        self._match_root=None

    def _resolve(self):
        try:
            value=self.bus.call_sync("org.freedesktop.DBus","/org/freedesktop/DBus",
                "org.freedesktop.DBus","GetNameOwner",GLib.Variant("(s)",(BUS,)),
                GLib.VariantType.new("(s)"),Gio.DBusCallFlags.NO_AUTO_START,1500,None).unpack()[0]
        except GLib.Error as exc:raise TransportError("UNAVAILABLE") from exc
        if not re.fullmatch(r":[0-9]+\.[0-9]+",value):raise TransportError("OWNER_GONE")
        return value

    def _rpc(self,op,fields):
        if self.closed or not self.owner or self._resolve()!=self.owner:
            raise TransportError("OWNER_GONE")
        raw=encode(dict(v=1,op=op,requestId=secrets.token_hex(16),**fields)).decode("utf-8")
        try:
            result=self.bus.call_sync(self.owner,PATH,IFACE,"BridgeRequest",
                GLib.Variant("(s)",(raw,)),GLib.VariantType.new("(s)"),
                Gio.DBusCallFlags.NO_AUTO_START,2000,None).unpack()[0]
        except GLib.Error as exc:raise TransportError("UNAVAILABLE") from exc
        result=decode(result.encode("utf-8"))
        if result.get("ok") is not True:
            # Never relay arbitrary server text to the browser.
            code=(result.get("error") or {}).get("code") if isinstance(result.get("error"),dict) else None
            raise TransportError(code if code in ("DISABLED","UNSUPPORTED","FORBIDDEN","REVOKED","STALE","LIMIT","RATE_LIMIT","BUSY","OWNER_GONE") else "DENIED")
        return result

    def connect(self, *, interval_updates=False, before_register=None):
        if self.session or self.closed:raise TransportError("INVALID")
        g=self.grant
        page=g.get("adapterId")=="page.chrome"
        scope="pages.preview" if page else "downloads.read"
        if (not page and g.get("adapterId") not in APPS) or scope not in g.get("scopes",[]) or g.get("expiresAt",0)<=time.time():
            raise TransportError("FORBIDDEN")
        self.owner=self._resolve()
        nonce=secrets.token_hex(32)
        h=self._rpc("hello",dict(adapterId=g["adapterId"],profileRef=g["profileRef"],clientNonce=nonce))
        if (h.get("clientOwner")!=self.bus.get_unique_name() or h.get("serverOwner")!=self.owner
            or h.get("clientNonce")!=nonce or h.get("adapterId")!=g["adapterId"] or h.get("profileRef")!=g["profileRef"]
            or h.get("grantGeneration")!=g["generation"] or h.get("expiresInMs")!=5000):
            raise TransportError("FORBIDDEN")
        try:
            valid=equal(h.get("serverProof"),proof(g["key"],"server",h))
            client=proof(g["key"],"client",h)
        except (KeyError,ValueError,TypeError) as exc:raise TransportError("FORBIDDEN") from exc
        if not valid:raise TransportError("FORBIDDEN")
        wants_match=not page and "downloads.match" in g.get("scopes",[])
        if interval_updates and page:raise TransportError("FORBIDDEN")
        fields=dict(challengeId=h["challengeId"],clientProof=client,requestedScopes=[scope])
        requested=[]
        if wants_match:
            fields["requestedScopes"].append("downloads.match")
            requested.append("match-v1")
        if interval_updates and h.get("features")==["interval-v1"]:
            requested.append("interval-v1")
        if requested:fields["features"]=requested
        # Subscribe on the verified unique owner before the session can exist.
        # No post-registration gap for a revocation or power transition.
        if before_register is not None:before_register()
        s=self._rpc("register",fields)
        features=s.get("features",[])
        if (not isinstance(features,list) or len(features)>len(requested)
                or any(f not in requested for f in features) or len(set(features))!=len(features)):
            raise TransportError("INVALID")
        expected_scopes=["downloads.read","downloads.match"] if "match-v1" in features else [scope]
        if (not isinstance(s.get("sessionId"),str) or not HEX32.fullmatch(s["sessionId"]) or not integer(s.get("epoch"),1)
            or s.get("scopes")!=expected_scopes or not integer(s.get("minIntervalMs"),500,5000)
            or not integer(s.get("maxActive"),1,32) or s.get("maxFrameBytes")!=MAX_FRAME):
            raise TransportError("INVALID")
        self.session={"sessionId":s["sessionId"],"epoch":s["epoch"]}
        self.features=features
        if "match-v1" in features:
            self._match_key=match_key(g["key"],s["sessionId"])
            self._match_root=GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        return {"minIntervalMs":s["minIntervalMs"],"maxActive":s["maxActive"],**({"features":features} if features else {})}

    def preview_page(self,value):
        if not self.session or self.grant.get("adapterId")!="page.chrome":raise TransportError("FORBIDDEN")
        if not isinstance(value,dict) or set(value)!={"title","origin","ttlMs"} or not isinstance(value["title"],str) or not isinstance(value["origin"],str) or not integer(value["ttlMs"],1,15000):raise TransportError("INVALID")
        reply=self._rpc("page-preview",{**self.session,**value})
        if reply.get("accepted") is not True or not integer(reply.get("expiresInMs"),1,value["ttlMs"]):raise TransportError("INVALID")
        return {"expiresInMs":reply["expiresInMs"]}

    def submit(self,value,match_path=None):
        if not self.session or self.grant.get("adapterId") not in APPS:raise TransportError("FORBIDDEN")
        if self.grant["expiresAt"]<=time.time():raise TransportError("REVOKED")
        v=snapshot_fields(value)
        a=self.grant["adapterId"]
        op="end" if v["state"] in TERMINAL else "snapshot"
        if match_path is not None and "match-v1" not in self.features:raise TransportError("FORBIDDEN")
        match={"matchTag":match_tag(self._match_key,self._match_root,match_path)} if "match-v1" in self.features else {}
        reply=self._rpc(op,{**self.session,**v,**match,"adapterId":a,"appId":APPS[a],"generation":1,
            "occurredAtMs":int(time.time()*1000),"type":"download","title":"浏览器下载",
            "actions":[],"window":None,"resourceRef":None,"ttlMs":30000})
        if reply.get("accepted") is not True or reply.get("seq")!=v["seq"]:
            raise TransportError("INVALID")
        return {"accepted":True,"seq":v["seq"]}

    def close(self):
        if self.closed:return
        try:
            if self.session:self._rpc("close",self.session)
        except TransportError:pass
        finally:
            self.session=None
            self.features=[]
            self._match_key=None
            self._match_root=None
            self.owner=None
            self.closed=True
