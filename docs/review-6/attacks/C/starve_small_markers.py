"""Attack: a flood of demands with small markers starves an honest user's small-marker demand past its window.

Why: an answer to a demand whose marker is under FEE+DUST (930 sats) needs a small coin that the keeper first
cuts with a transaction of its own (rule D9). The cut spends the change of the cut before it, and the answer spends
the cut. So every such answer joins ONE row of transactions that are in no block yet, and a node takes at most 64 of
those (chain.MAX_CONNECTED, as Bitcoin Core does). One look therefore answers about 32 small-marker demands. Anyone who
holds a note can demand it as often as they like (SPEC 12.14), so they can queue more than that, ahead of an
honest user's demand (answers go in the order the windows end). Run: python3 starve_small_markers.py N
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "proto"))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 400
sys.argv = [sys.argv[0], "--attacks", "0", "0"]  # driver_tests then defines its World and runs nothing
import driver_tests as T
from btc import p2wsh
from receipts import DEFAULT, OVERDUE, BAD_ANSWER
from watcher import Watcher

W = T.World(window=20, marker_min=500, coin=1_000_000, coins=8, tag="starve")
na, siga, keya, sa, ka = W.live_note(amount=50_000)   # the attacker's note
nh, sigh, keyh, sh_, kh = W.live_note(amount=50_000)  # an honest user's note
spk = p2wsh(W.purse_script)
coins = [W.chain.faucet(spk, 20_000) for _ in range(N + 1)]
W.blocks(W.D.reorg_depth + 1)
start = W.chain.height
with W.chain.block():
    for i in range(N):
        W.demand(na, siga, ka, coin=coins[i])           # the attacker: N demands on its own note, 500-sat markers
    hd = W.demand(nh, sigh, kh, coin=coins[N])           # the honest user's demand, in the same block, after them
dh = W.chain.get_tx(hd.txid)[1]
print(f"N={N} attacker demands and 1 honest demand in block {dh}; window {nh.window}")
def one_block():
    """One block, as on a real chain: the keeper looks once, and what it hands over is the next block (else an empty one)."""
    before = W.chain.height
    W.net.on_block()
    W.look()
    if W.chain.height == before:
        W.chain.mine(1)
    assert W.chain.height == before + 1

valid = dh + nh.window  # the block in which the user's take-back first can be mined
while W.chain.height < valid - 1:
    one_block()
# the keeper has had every block up to valid-1 to get its answer confirmed (SPEC 7.4)
took = W.chain.spender(hd.txid, 0) is None and W.take_back(nh, keyh, hd)
print("take-back valid in block", valid, "; chain height", W.chain.height, "; honest marker still unanswered, user took it back:", took)
if took:
    W.chain.mine(1)
row = Watcher(W.chain, W.bulletin).judge(hd, dh)
print("watcher:", row["outcome"], "-", row["detail"][:100])
from proof import build_default_proof, verify_default_proof
p = build_default_proof(W.chain, nh, sigh, hd.txid)
print("default proof checks from headers alone:", verify_default_proof(p, W.chain.merkle_root)[0])
unanswered = sum(1 for m in W.D.demands if W.chain.spender(*m) is None)
print("attacker demands still unanswered:", unanswered, "| keeper coins on hand:", sum(c[2] for c in W.D.coins.coins),
      "| note owed:", nh.amount, "| the keeper had paid it on chain:", W.K.recs[nh.hash()].payout_at is not None)
import collections
why = collections.Counter(l.split(": ", 1)[1][:70] if "could not answer" in l or "not accepted" in l else None for l in W.D.log)
why.pop(None, None)
print("why answers were put off (count):", dict(why))
