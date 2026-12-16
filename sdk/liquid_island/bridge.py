"""Opt-in task reporting for cooperating local programs.

No worker thread, polling, auto-grant, subprocess per update, or task control.
Call from the program's existing progress callback. Reporting errors do not
interrupt scientific/compilation work unless strict=True was requested.
"""
import math
import time
from .client import AgentSession, DirectTransport, IslandError, bounded_text
from .policy import PolicyError

class Task:
    def __init__(self, session, title, total=None, *, interval=2.0, strict=False, clock=time.monotonic):
        self.session=session
        self.title=bounded_text(title,150)
        if total is not None and (type(total) is not int or not 0<total<=2**53-1):
            raise ValueError("total must be a positive safe integer or None")
        if type(interval) not in (float,int) or not math.isfinite(interval) or not .5<=interval<=60:
            raise ValueError("interval must be 0.5–60 seconds")
        self.total=total;self.interval=interval;self.strict=bool(strict);self.clock=clock
        self.handle=None;self.state="new";self.last=-math.inf;self.done=0
        self.error=None;self.subtitle=""
    def _report(self,call,*,allow_rate_skip=False):
        try:
            result=call()
            self.last=self.clock()
            return result
        except (IslandError,PolicyError,OSError) as exc:
            self.error=getattr(exc,"code","UNAVAILABLE")
            if allow_rate_skip and self.error=="RATE_LIMIT":return None
            self.state="detached"
            if self.strict:raise
            return None
    def start(self):
        if self.state!="new":raise RuntimeError("Task already started")
        self.state="running"
        r=self._report(lambda:self.session.activity(self.title,0.0 if self.total is not None else None))
        if r:self.handle=r["handle"]
        return self
    def update(self,done,subtitle=""):
        if self.state not in ("running","detached"):raise RuntimeError("Task is not running")
        if type(done) is not int or not self.done<=done<=2**53-1 or (self.total is not None and done>self.total):
            raise ValueError("Invalid or regressing task progress")
        subtitle=bounded_text(subtitle,240,False)
        self.done=done;self.subtitle=subtitle
        return self.heartbeat()
    def heartbeat(self):
        """Renew via an existing application callback; never starts a timer.

        Call during long epochs/builds (e.g. from batch/progress callbacks).
        Keeps the latest real progress, never estimates advancement. A
        detached/revoked task cannot be recreated implicitly.
        """
        if self.state=="detached":return False
        if self.state!="running":raise RuntimeError("Task is not running")
        if self.clock()-self.last<self.interval:return False
        progress=self.done/self.total if self.total is not None else None
        return bool(self._report(lambda:self.session.update(self.handle,progress,self.subtitle),allow_rate_skip=True))
    def end(self, outcome="completed"):
        if outcome not in ("completed","failed","cancelled"):raise ValueError("Invalid outcome")
        if self.state in ("new","ended"):return False
        try:
            if self.state=="detached" or not self.handle:return False
            # Success display still obeys the shared write-rate boundary.
            # If a terminal update is too early (including another task's
            # mutation), remove this owned activity instead of inventing a
            # successful terminal card or leaving stale progress visible.
            if outcome=="completed" and self.clock()-self.last>=.5:
                if self._report(lambda:self.session.finish(self.handle,self.title+" · 已完成"),allow_rate_skip=True):
                    return True
            if self.state=="detached":return False
            return bool(self._report(lambda:self.session._discard_activity(self.handle)))
        finally:
            self.state="ended"
    def __enter__(self):return self.start()
    def __exit__(self,typ,value,tb):
        try:self.end("completed" if typ is None else "cancelled" if issubclass(typ,KeyboardInterrupt) else "failed")
        except (IslandError,PolicyError,OSError):
            if typ is None and self.strict:raise
        return False

class TaskBridge:
    """One local task-session per cooperating process; explicit existing grant."""
    def __init__(self,profile,*,strict=False,interval=2.0,store=None,transport=None,clock=time.monotonic):
        self.strict=strict;self.interval=interval;self.clock=clock
        self.session=None
        try:
            # Require direct Gio for high-frequency reporting; do not spawn CLI.
            self.session=AgentSession(profile,store=store,transport=transport if transport is not None else DirectTransport(),clock=clock)
        except (ImportError,IslandError,PolicyError,OSError):
            if strict:raise
        self.closed=False
    def task(self,title,total=None):
        if self.closed:raise RuntimeError("Bridge closed")
        return Task(self.session or _Unavailable(),title,total,interval=self.interval,strict=self.strict,clock=self.clock)
    def close(self):
        if self.closed:return
        self.closed=True
        if self.session:self.session.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()

class _Unavailable:
    def activity(self,*args):raise IslandError("Local bridge unavailable","UNAVAILABLE")
