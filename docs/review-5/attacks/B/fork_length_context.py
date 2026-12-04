"""fork_length_context.py: what "a reorg no deeper than reorg_depth" leaves open in the chain model.

Context for the two reorg findings, not a finding. `Chain.rewind(h)` removes the blocks above h; the
tests then add as many blocks as they like. So the model bounds how many blocks a reorg removes, and
not how long the fork that replaces them is. With that, a reorg that removes one block, the keeper's
answer, and replaces it with `window` blocks ending in the take-back, defaults any keeper at once.
That is a miner who out-mines everybody else for a whole window: censorship, which no window length
here can stop. So the findings use forks only one block longer than what they replace.

Run from anywhere:  python3 attacks/fork_length_context.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import World  # noqa: E402


W = World(window=12, tag="fork-length")
n, sig, key, s, k = W.live_note()
d_tx = W.demand(n, sig, k)
W.tick()
_ans, _i, a = W.chain.spender(d_tx.txid, 0)
d = W.chain.get_tx(d_tx.txid)[1]
print(f"demand at {d}, the keeper's answer at {a} (the very next block): {W.verdict(d_tx)}")
W.chain.rewind(a - 1)  # one block removed: the answer
W.chain.mine(d + W.K.window - 1 - W.chain.height)
assert W.chain.submit(W.take_back_tx(n, key, d_tx)).ok
added = W.chain.height - (a - 1)
W.tick()  # the keeper looks: its answer cannot go back in, so it pays the note again from the same coin
print(f"after a reorg that removed 1 block and added {added}, the last holding the take-back: {W.verdict(d_tx)}")
W.close()
