"""a01 and one reorg the keeper is built for: the note is paid by nobody any more, and the keeper's coin is gone.

The payment that a01 makes the software forget is not in `sent`, but its change is listed as a coin of the keeper's own making (rule D9:
"which the keeper can put back"). The second payment spends that change. A reorg takes both out. The software hands the second over at every
block, and it can never go in: the first, which it rests on, is handed over by nobody. (On the chain model. A node would put the first back
into its own mempool, as long as it runs and keeps it.)
"""
from common import *
from a01_node_goes_quiet_after_a_payment import Node

print()
print(__doc__.split("\n")[0])
W = World(window=20, coins=1)
n, sig, key, s, k = W.live_note(50_000)
W.blocks(4)
d = W.demand(n, sig, k)
real = W.D.chain
W.D.chain = Node(real, lambda tx: any(o.spk == n.pay_spk() for o in tx.vout), False)
W.look()
W.D.chain = real
W.look()
print(f"  after the node was quiet for a moment: {W.paid_to(n):,} sats paid for a note of {n.amount:,}; the keeper can spend {W.D._can_spend():,}")
top = W.chain.height
W.chain.rewind(top - 2)  # a reorg of two blocks, which is less than the keeper is built for
W.chain.mine(3)
W.tick()
while W.chain.spender(d.txid, 0) is None:
    if not W.take_back(n, key, d):
        W.blocks(1)
print(f"  after a reorg of two blocks: {W.paid_to(n):,} sats paid, the books say {W.K.recs[n.hash()].state!r}, the keeper can spend {W.D._can_spend():,}, the demand reads {W.verdict(d)}, audit {W.K.audit()}")
assert W.verdict(d) == DEFAULT and W.paid_to(n) == 0 and W.D._can_spend() == 0
W.close()
