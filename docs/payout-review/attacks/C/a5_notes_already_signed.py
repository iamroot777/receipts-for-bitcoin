"""Item 6/7: "changes nothing in a note" is true, but the notes already in the field keep the windows they were signed with.
The proposal needs a window of at least 3R+3 for a plain demand; today's code needs 2R+2. A note signed with window 10 (R = 3) is
honoured today and is not under the proposal, against the reorgs the proposal defines (one reorg that puts the kept-back demand
as low as it can, one more that leaves the keeper's last transaction out and puts the take-back in). No Lightning.
usage: python3 a5_notes_already_signed.py [today|proposal] [note_window]"""
import sys
from pworld import *

which = sys.argv[1] if len(sys.argv) > 1 else "proposal"
nw = int(sys.argv[2]) if len(sys.argv) > 2 else 10
R = 3
if which == "today":
    W = World(window=nw, answer_margin=2, reorg_depth=R)
else:
    W = pworld(window=16, reorg_depth=R); W.K.window = nw      # the keeper's software runs with 16; this note was signed with nw
n, sig, key, s, k = W.live_note()
assert n.window == nw
coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
W.blocks(4)
pocket = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script)); W.bulletin[pocket.txid] = (n, sig)
top = W.chain.height
W.chain.rewind(top - R)
assert W.chain.submit(pocket).ok
while W.chain.height <= top: W.chain.mine(1)
W.tick()
d = W.chain.get_tx(pocket.txid)[1]; valid_at = d + nw
tb = build_default(n, key, (pocket.txid, 0, pocket.vout[0].value), p2wsh(W.purse_script))
worst = None
# the keeper works; find the moment the last transaction of the keeper's is least deep, and reorg it out
log = []
for step in range(3 * R + 8):
    sp = W.chain.spender(pocket.txid, 0)
    a = sp[2] if sp else None
    if a is not None and W.chain.height == a + R - 1:
        break
    W.blocks(1)
sp = W.chain.spender(pocket.txid, 0)
if sp is None:
    print(which, "window", nw, ": the keeper had not answered by block", W.chain.height, "(take-back valid in", valid_at, ")")
else:
    a = sp[2]; tip = W.chain.height
    print(f"{which}: note window {nw}; demand block {d}; answer block {a}; take-back valid in {valid_at}; reorg at tip {tip}")
    W.chain.rewind(a - 1)
    took = False
    while W.chain.height <= tip:
        if W.chain.height + 1 >= valid_at and not took and W.chain.submit(tb).ok: took = True
        else: W.chain.mine(1)
    W.tick(); W.blocks(2 * R + 3)
print("verdict:", W.verdict(pocket), "| audit:", W.K.audit())
W.close()
