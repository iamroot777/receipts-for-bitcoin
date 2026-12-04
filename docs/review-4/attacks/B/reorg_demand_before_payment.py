"""reorg_demand_before_payment.py: a reorg puts a demand at a height before a Lightning payment the keeper started.

Rule D5 keeps a Lightning payment inside the window on one premise: a demand the keeper cannot see yet has
not started its window yet. The keeper starts no payment while a demand on the note waits, and allows a
payment `window - answer_margin` blocks, so that a demand made after the payment started is answered in time.

A reorg breaks the premise. The keeper starts a withdrawal at height h0, with no demand in its chain. The
new chain then holds the user's demand at a height below h0. Its window has been running since before the
payment began. The payee (the user's own node) holds the payment to its last block and lets it fail. The
keeper waits (rule K9), as it must, learns it has to pay one block too late, and the user takes its marker.

`depth` below is how many blocks before the payment's start the demand lands. One block is absorbed by the
margin. Two leave the keeper's answer in the first block in which the take-back is valid too (a race the
spec says the keeper must not be in). Three make it late for certain. The keeper looks at every block first.
"""
from _world import World, signed

from btc import p2wsh
from driver import invoice_details
from keeper import PAYING
from receipts import DEFAULT, OPEN


def run(depth, tag):
    W = World(window=12, tag=tag)
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
    fork = W.chain.height  # the new chain branches off here
    W.blocks(depth)  # blocks of the old chain, read by the keeper: no demand in them
    h0 = W.chain.height
    own = W.net.node(f"user's own node {tag}", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    assert W.K.recs[n.hash()].state == PAYING and own.held(n.release)
    # The reorg: the new chain branches off at `fork` and holds the user's demand in its first block.
    W.chain.rewind(fork)
    d = W.demand(n, sig, k, coin=coin)
    hd = W.chain.get_tx(d.txid)[1]
    while W.chain.height < h0:
        W.chain.mine(1)
    W.tick()
    print(f"  depth {depth}: payment started at height {h0} (expires {h0 + W.D.longest_wait}); the new chain has the "
          f"demand in block {hd}; take-back valid from block {hd + W.K.window}; verdict {W.verdict(d)}")
    took = False
    while W.chain.spender(d.txid, 0) is None:
        took = W.take_back(n, key, d)  # the keeper has looked at this height already
        if took:
            break
        W.blocks(1)  # the payee holds the payment and lets it run out
    sp = W.chain.spender(d.txid, 0)
    row = W.row(d)
    print(f"  depth {depth}: marker spent in block {sp[2]} by {'the take-back' if took else 'the keeper'}: "
          f"{row['outcome']}")
    W.close()
    return row["outcome"], sp[2], hd


print("the user lets its withdrawal run out; the keeper looks at every block before the user acts")
results = {depth: run(depth, f"rd{depth}") for depth in (1, 2, 3)}
assert results[1][0] != DEFAULT, "a one-block reorg should be absorbed by the margin"
assert results[3][0] == DEFAULT, "the attack did not work"
outcome, at, hd = results[2]
print(f"depth 2: the keeper's answer is in block {at}; the last block inside the window was {hd + 11}")
print("RESULT: with a reorg of 3 blocks the honest keeper defaults while it waits for its own payment, as K9 tells it")
