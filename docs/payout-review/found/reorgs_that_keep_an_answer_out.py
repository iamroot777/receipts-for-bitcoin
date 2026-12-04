"""Reorgs, each no deeper than the keeper's software is built for and each one block longer than what it
takes away, that leave the keeper's answer out every time. The last one puts the user's take-back in.

Written by the agent on 2 December 2026, to test a sentence of SPEC 12.11: that the software survives "any
number of such reorgs one after another". It does not, and no software could: this is a miner keeping the
answer out of the chain. A plain demand on a live note. No Lightning.
"""
from world import *

W = World(window=12)
R = W.D.reorg_depth
n, sig, key, s, k = W.live_note()
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
W.blocks(5)
demand = W.demand(n, sig, k, coin=coin)
W.tick()
d = W.chain.get_tx(demand.txid)[1]
valid_at = d + W.K.window
take_back = build_default(n, key, (demand.txid, 0, demand.vout[0].value), p2wsh(W.purse_script))
print(f"the demand is in block {d}; the take-back is valid in block {valid_at}")
reorgs, took = 0, False
while not took:
    a = W.chain.spender(demand.txid, 0)[2]  # where the keeper's answer is now
    while W.chain.height < a + R - 1:  # as late as a reorg of R blocks still reaches it
        W.blocks(1)
    tip = W.chain.height
    W.chain.rewind(a - 1)
    reorgs += 1
    while W.chain.height <= tip:  # the new fork: one block longer, and the answer is left out
        if W.chain.height + 1 >= valid_at and not took and W.chain.submit(take_back).ok:
            took = True
        else:
            W.chain.mine(1)
    print(f"reorg {reorgs}: the answer was in block {a}; {tip - (a - 1)} blocks out, {W.chain.height - (a - 1)} in; "
          f"the tip is {W.chain.height}" + ("; the take-back is in" if took else ""))
    W.tick()
W.blocks(3)
print("verdict:", W.verdict(demand), "| the books' own check:", W.K.audit())
W.close()
