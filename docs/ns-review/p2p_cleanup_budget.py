"""Fixed per-process cleanup deadline; no global timer or system mutation."""
from contextlib import contextmanager
from contextvars import ContextVar
import time

class CleanupTimeout(RuntimeError):pass
_deadline=ContextVar("p2p_cleanup_deadline",default=None)

def remaining(maximum=2.0):
    d=_deadline.get()
    if d is None:return float(maximum)
    left=d-time.monotonic()
    if left<=0:raise CleanupTimeout("CleanupDeadlineExceeded")
    return min(float(maximum),left)

@contextmanager
def budget(seconds):
    if type(seconds) not in (int,float) or not 0<seconds<=17:raise CleanupTimeout("CleanupDeadlineInvalid")
    token=_deadline.set(time.monotonic()+seconds)
    try:yield
    finally:_deadline.reset(token)
