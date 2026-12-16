"""One-shot user intent relay for a cooperating local policy broker.

This is not a system permission, a command executor, a grant writer, or a
replacement for IntentOS Broker/Policy/ledger. The broker supplies its own
immutable request digest and generation, and must revalidate them at execution.
No background thread, automatic retry, or approval on timeout.
"""
from dataclasses import dataclass
import re
import time
import threading
from functools import wraps

from .client import AgentSession, DirectTransport, IslandError, bounded_text
from .policy import PolicyError

_HEX = re.compile(r"[a-f0-9]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")

@dataclass(frozen=True)
class ApprovalIntent:
    request_id: str
    generation: int
    digest: str
    summary: str
    details: str

    def __post_init__(self):
        if not isinstance(self.request_id,str) or not _ID.fullmatch(self.request_id):
            raise ValueError("Invalid broker request identity")
        if type(self.generation) is not int or not 1<=self.generation<=2**53-1:
            raise ValueError("Invalid broker generation")
        if not isinstance(self.digest,str) or not _HEX.fullmatch(self.digest):
            raise ValueError("Expected broker-generated SHA-256")
        # Do not silently truncate displayed operation information.
        for value,limit in ((self.summary,70),(self.details,200)):
            if not isinstance(value,str) or not value.strip() or len(value)>limit or any(ord(c)<32 or ord(c)==127 or 0x202a<=ord(c)<=0x202e or 0x2066<=ord(c)<=0x2069 or 0xd800<=ord(c)<=0xdfff for c in value):
                raise ValueError("Invalid approval description")
            bounded_text(value,limit)

def _serialized(method):
    @wraps(method)
    def guarded(self,*args,**kwargs):
        with self._lock:
            return method(self,*args,**kwargs)
    return guarded

class ApprovalRelay:
    def __init__(self, *, profile="intentos", store=None, transport=None, clock=time.monotonic):
        self.clock=clock
        self._lock=threading.RLock()
        self.session=AgentSession(profile,store=store,transport=transport if transport is not None else DirectTransport(),clock=clock)
        self.intent=None;self.handle=None;self.deadline=0;self.closed=False;self._polling=False
    @_serialized
    def start(self,intent,ttl=60):
        if self.closed or self.intent is not None:raise RuntimeError("Single-use approval relay")
        if not isinstance(intent,ApprovalIntent) or type(ttl) is not int or not 1<=ttl<=120:
            raise ValueError("Invalid approval request")
        self.intent=intent;self.deadline=self.clock()+ttl
        try:
            # Short digest prefix helps distinguish requests in the card.
            r=self.session.ask(intent.summary,mode="approve",body=intent.details+" · "+intent.digest[:12],ttl=ttl)
            self.handle=r["handle"]
        except BaseException:
            self.close()
            raise
        return {"status":"pending","request_id":intent.request_id,"generation":intent.generation}
    def poll(self,current,wait_seconds=0):
        if type(wait_seconds) not in (int,float) or not 0<=wait_seconds<=5:raise ValueError("Wait must be 0–5 seconds")
        with self._lock:
            if self.closed or self.intent is None or not self.handle:
                return {"status":"unavailable","approved":False}
            if current!=self.intent:reason="stale"
            elif self.clock()>=self.deadline:reason="timed_out"
            else:reason=None
            if reason is None:
                if self._polling:return {"status":"pending","approved":False}
                self._polling=True;handle=self.handle
                remaining=self.deadline-self.clock()
            else:
                # Invalidate atomically before another poll can consume a reply.
                self.closed=True;self.handle=None
        if reason:
            self.session.close();return {"status":reason,"approved":False}
        try:
            # A bounded RPC, outside the relay lock. Reserve time for the reply.
            budget=max(.05,min(5,remaining))
            result=self.session.result(handle,min(wait_seconds,max(0,budget-.25)),rpc_timeout=budget)
        except (IslandError,PolicyError,OSError):
            result={"status":"unavailable","ok":False}
        except BaseException:
            self.close()
            raise
        with self._lock:
            self._polling=False
            if self.closed or self.handle!=handle:
                return {"status":"unavailable","approved":False}
            if self.clock()>=self.deadline:
                result={"status":"timed_out","ok":False}
            status=result.get("status")
            if result.get("ok") is True and status=="pending":
                return {"status":"pending","approved":False}
            approved=(result.get("ok") is True and status=="answered" and result.get("type")=="action" and result.get("action")=="approve")
            intent=self.intent
            # Consume the terminal result exactly once, before releasing lock.
            self.closed=True;self.handle=None
        self.session.close()
        return {"status":"approved" if approved else status if status in ("denied","dismissed","timed_out","cancelled","unavailable") else "unavailable",
                "approved":approved,"request_id":intent.request_id,"generation":intent.generation,"digest":intent.digest}
    def close(self):
        with self._lock:
            if self.closed:return
            self.closed=True;self.handle=None
        # One owned question, bounded cleanup; no wait for in-flight poll lock.
        self.session.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
