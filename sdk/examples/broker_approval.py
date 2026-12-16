"""Example adapter, not an IntentOS executor.

Invoke only from the actual broker after policy requests human review.
Use the broker's existing event loop to call poll, not a new daemon.
"""
from liquid_island.approval import ApprovalIntent,ApprovalRelay

def begin_review(request_id,generation,digest,summary,details):
    # User must explicitly grant the 'intentos' profile interact beforehand.
    intent=ApprovalIntent(request_id,generation,digest,summary,details)
    relay=ApprovalRelay(profile="intentos")
    relay.start(intent,ttl=60)
    return relay,intent

def receive_intent(relay,current_intent):
    # Caller obtains current_intent afresh from the broker ledger.
    # A positive result is only evidence of UI assent. The real broker must
    # still recheck policy, current digest/generation, expiry and single use.
    return relay.poll(current_intent,wait_seconds=0)
