"""a01's sibling. The hand-over is interrupted by something that is no `Exception`: a cancelled task, Ctrl-C.

`_hand_over` catches `Exception` and counts the transaction as sent. asyncio.CancelledError and KeyboardInterrupt are BaseExceptions and
pass through it. `withdraw_on_chain` and `_pay_what_is_due` catch BaseException and tell the books that nothing was sent. A server that
cancels a request when its client hangs up, while the keeper's node has just taken the payment, leaves the note owed and paid.
"""
import asyncio

from common import *

print(__doc__.split("\n")[0])
W = World(window=20)
n, sig, key, s, k = W.live_note(50_000)
real = W.D.chain.submit


def submit(tx):
    real(tx)  # the node has it
    W.D.chain.submit = real
    raise asyncio.CancelledError()


W.D.chain.submit = submit
ask = signed(key, "withdraw on chain", n, [])
try:
    W.D.withdraw_on_chain(n.hash(), ask)
except asyncio.CancelledError:
    print(f"  the request was cancelled; the chain holds {W.paid_to(n):,} sats at the note's address; the books say {W.K.recs[n.hash()].state!r}; watched by the software: {len(W.D.sent)}")
W.D.withdraw_on_chain(n.hash(), ask)  # the user's client tries the same signed request again, as clients do
W.blocks(5)
print(f"  the same request once more: {W.paid_to(n):,} sats paid for a note of {n.amount:,}; audit {W.K.audit()}")
assert W.paid_to(n) == 2 * n.amount
W.close()
