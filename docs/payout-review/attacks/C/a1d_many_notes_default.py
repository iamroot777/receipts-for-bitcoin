"""Item 4, run to the end: k notes with held Lightning payments that end at the same height, the demands put
below the payments' start by a reorg, then a second reorg that takes the first answer out and puts a take-back in.
On the chain model, where a transaction is a block. usage: python3 a1d_many_notes_default.py [k] [lag]"""
import sys
from pworld import *

k = int(sys.argv[1]) if len(sys.argv) > 1 else 6
lag = int(sys.argv[2]) if len(sys.argv) > 2 else 0
window = 24
W = pworld(window=window); R = W.D.reorg_depth; L = W.D.longest_wait_for(window); W.net.late = lag
held = [W.live_note(amount=50_000) for _ in range(k)]
coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]
W.blocks(8)
kept = []
for (n, sig, key, s, tk), coin in zip(held, coins):
    d = build_demand(n, tk, coin, W.purse, W.purse_script, p2wsh(W.purse_script)); W.bulletin[d.txid] = (n, sig); kept.append(d)
own = W.net.node("own", own_software=True); S = W.chain.height
for n, sig, key, s, tk in held:
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=L)
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
W.chain.rewind(S - R)
for d in kept: assert W.chain.submit(d).ok
while W.chain.height <= S: W.chain.mine(1)
W.tick()
# run until every demand is answered, then pick the demand whose answer is the tightest
while any(W.chain.spender(d.txid, 0) is None for d in kept): W.blocks(1)
rows = []
for (n, sig, key, s, tk), d in zip(held, kept):
    dh = W.chain.get_tx(d.txid)[1]; a = W.chain.spender(d.txid, 0)[2]
    rows.append((dh + window - (a + R), n, key, d, dh, a))
rows.sort(key=lambda r: -r[5])           # the LAST answer: the others are already buried by the keeper's own blocks
m, n, key, d, dh, a = rows[0]
print(f"k={k} lag={lag}: demand in block {dh}, answer in block {a}, take-back valid in block {dh+window}; "
      f"slack {m} (need >= 1); tip when the keeper is done: {W.chain.height}")
while W.chain.height < a + R - 1:
    W.blocks(1)                           # the attacker waits for the last moment a reorg of R blocks still reaches the answer
tip = W.chain.height
assert tip - (a - 1) <= R, "that reorg would be deeper than R"
W.chain.rewind(a - 1)
tb = build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script))
took = False
while W.chain.height <= tip:
    if W.chain.height + 1 >= dh + window and not took and W.chain.submit(tb).ok:
        took = True
    else:
        W.chain.mine(1)
print("take-back in the new fork:", took, "| blocks out", tip - (a - 1), "in", W.chain.height - (a - 1), "(R =", R, ")")
W.tick(); W.blocks(R + 2)
print("verdict:", W.verdict(d), "| audit:", W.K.audit())
W.close()
