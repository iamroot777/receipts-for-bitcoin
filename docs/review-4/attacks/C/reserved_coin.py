"""reserved_coin.py: rule D7 pays a note again "from the same coin" if its payout drops out of the chain, so that only one of
the two can ever be in the chain. That holds only if no OTHER transaction of the keeper's can spend that coin.

Coin X = (A1, 0) is the output of a pointer answer A1. The next pointer answer A2 rides on X (D7: "the newest coin that exists
only if that payout does"). The Driver never takes X out of its pool when A2 spends it. A reorg drops A2 and its demand; the
keeper forgets A2 (it cannot be sent again). X is deep enough, so the keeper funds the payout P of another note N with X.
Then a second reorg drops P, and the user re-posts the old demand and the keeper's old answer A2 (anyone who saw it can).
A2 spends X. P can never come back, and the "pay again from the same coin" cannot be built: X is spent.
N is never paid, its books say "paying on chain" for ever, and the demand on N gets a default.

    cd DIR/proto && python3 ../attacks/reserved_coin.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reorg_fuzz import World  # noqa
from btc import p2wsh, sha256
from receipts import build_default
from watcher import Watcher

W = World(window=8, tag="reserved")
# keep the keeper's pool small and shaped: two plain coins only, so that the choice of coin is not luck
W.D.coins.coins = W.D.coins.coins[:3]


def live_note(amount=50_000):
    key = W.user("u"); s = sha256(b"rel" + key.pub)
    n, sig, inv = W.D.deposit(key.pub, amount, sha256(s), "d")
    p = W.net.node("c").pay(inv); W.tick()
    return n, sig, key, s, p.secret


M, M_sig, M_key, M_s, M_k = live_note()
N, N_sig, N_key, N_s, N_k = live_note()
old = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(5)]  # the users' coins: older than everything below
W.blocks(1)
# --- 1. M is paid (payout T0), then pointed at twice: A1 rides on T0's change, A2 rides on A1's output X
d1 = W.demand(M, M_sig, M_k, coin=old[0]); W.tick()
T0 = W.chain.spender(d1.txid, 0)[0]
d2 = W.demand(M, M_sig, M_k, coin=old[1]); W.tick()
A1 = W.chain.spender(d2.txid, 0)[0]
X = (A1.txid, 0)
h_A1 = W.chain.get_tx(A1.txid)[1]
d3 = W.demand(M, M_sig, M_k, coin=old[2]); W.tick()
A2 = W.chain.spender(d3.txid, 0)[0]
assert (A1.txid, 0) in [(i.txid, i.vout) for i in A2.vin], "A2 rides on X"
print("X = output 0 of A1 (height", h_A1, "); A2 spends X; X still listed in the keeper's pool:", any(c[:2] == X for c in W.D.coins.coins))
# --- 2. reorg 1: A2 and its demand are gone; A1 stays. The keeper forgets A2 (its demand cannot come back by itself)
W.chain.rewind(h_A1)
W.tick()
print("A2 still in keeper's `sent`:", A2.txid in W.D.sent)
# --- 3. X gets deep; the keeper must pay note N on a demand and picks X as its coin
W.blocks(W.K.window)
dN = W.demand(N, N_sig, N_k, coin=old[3]); W.tick()
P = W.chain.spender(dN.txid, 0)[0]
print("P (payout of N) inputs:", [(i.txid[:6], i.vout) for i in P.vin], "; spends X:", X in [(i.txid, i.vout) for i in P.vin])
h_dN = W.chain.get_tx(dN.txid)[1]
# --- 4. reorg 2: P and dN are dropped. The user re-posts d3 and sends the keeper's old answer A2 (both signed, both seen)
W.chain.rewind(h_dN - 1)
r1 = W.chain.submit(d3); r2 = W.chain.submit(A2)
print("old demand d3 back:", r1.ok, "; keeper's old answer A2 back:", r2.ok, "(A2 now spends X)")
W.tick()
dN2 = W.demand(N, N_sig, N_k, coin=old[4])
dh = W.chain.get_tx(dN2.txid)[1]
for _ in range(W.K.window + 1):
    W.blocks(1)
    if W.chain.height + 1 >= dh + W.K.window:
        tb = build_default(N, N_key, (dN2.txid, 0, dN2.vout[0].value), p2wsh(W.purse_script))
        if W.chain.submit(tb).ok:
            break
row = Watcher(W.chain, W.bulletin).judge(dN2, dh)
paid = sum(v for _t, _o, v, _h in W.chain.outputs_to(N.pay_spk()))
print("verdict on the demand on N:", row["outcome"], "| sats at N's address:", paid, "| N's state in the books:", W.K.recs[N.hash()].state)
print("keeper log tail:", W.D.log[-2:])
