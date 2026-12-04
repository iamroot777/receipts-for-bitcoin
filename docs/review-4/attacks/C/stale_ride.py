"""stale_ride.py: Driver.rides[payout_txid] names "the newest coin that exists only if that payout does". After each pointer
answer the entry is moved to that answer's output. A reorg that drops the pointer answer but keeps the payout leaves the entry
naming a coin that does not exist. Every later pointer answer on that payout spends it, is refused ("input is missing"), and the
demand is retried and refused at every block until the payout is `window` blocks deep. Honest keeper, awake, solvent, all
rules followed: its answer margin is gone.

    cd DIR/proto && python3 ../attacks/stale_ride.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reorg_fuzz import World  # noqa
from btc import p2wsh, sha256
from receipts import build_default, PAID, PAID_EARLIER
from watcher import Watcher

W = World(window=12, tag="stale")
key = W.user("u"); s = sha256(b"stale-release"); n, sig, inv = W.D.deposit(key.pub, 50_000, sha256(s), "d")
p = W.net.node("c").pay(inv); W.tick()
old1, old2, old3 = (W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(3))  # the user's, older than everything below
W.blocks(1)

d1 = W.demand(n, sig, p.secret, coin=old1); W.tick()
T = W.chain.spender(d1.txid, 0)[0]
hT = W.chain.get_tx(T.txid)[1]
print("payout (the answer to demand 1) is in block", hT, "; keeper rides:", {k[:6]: v[0][:6] for k, v in W.D.rides.items()})

d2 = W.demand(n, sig, p.secret, coin=old2); W.tick()
A2 = W.chain.spender(d2.txid, 0)[0]
print("demand 2 answered by a pointer that rides on the payout's change coin:", len(A2.vin), "inputs; keeper rides:",
      {k[:6]: v[0][:6] for k, v in W.D.rides.items()}, "(A2 =", A2.txid[:6] + ")")

# a reorg removes demand 2 and its answer; the payout stays
W.chain.rewind(hT)
print("after reorg: tip", W.chain.height, "payout still in chain:", W.chain.get_tx(T.txid) is not None)
W.tick()
# the user sends a third demand at once
d3 = W.demand(n, sig, p.secret, coin=old3)
dh = W.chain.get_tx(d3.txid)[1]
print("demand 3 at height", dh, ": its window ends / take-back valid in block", dh + W.K.window)
answered_at = None
refused = 0
while answered_at is None and W.chain.height < dh + W.K.window + 2:
    W.chain.mine(1)
    # the user is quick: the instant the take-back becomes valid it tries it, before the keeper's software has run
    if os.environ.get("NORACE") is None and W.chain.height + 1 >= dh + W.K.window:
        tb = build_default(n, key, (d3.txid, 0, d3.vout[0].value), p2wsh(W.purse_script))
        if W.chain.submit(tb).ok:
            print("USER TOOK THE MARKER BACK in block", W.chain.height)
            break
    W.tick()
    if W.chain.spender(d3.txid, 0) is not None:
        answered_at = W.chain.spender(d3.txid, 0)[2]
refused = sum("was not accepted" in l for l in W.D.log)
print("keeper refusals logged:", refused, "; last:", [l for l in W.D.log if "not accepted" in l][-1:])
row = Watcher(W.chain, W.bulletin).judge(d3, dh)
print("verdict on demand 3:", row["outcome"], "-", row["detail"][:90])
