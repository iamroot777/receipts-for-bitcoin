"""reorg_vs_payment.py: rule D5 counts a Lightning payment's longest life from the height at which the keeper started it.
A reorg can put the user's demand at a height BELOW that start. Lightning is not reorged: the HTLC's expiry is an absolute
height (start + final_wait). The demand's window then ends earlier, relative to the payment, than D5 assumed.

An honest keeper that is awake at every block, follows every rule, and starts a payment of exactly the longest wait it allows
(D5: window - 2) gets a default. The new chain is as tall as the old one (a realistic reorg), no chain height goes backwards.

    cd DIR/proto && python3 ../attacks/reorg_vs_payment.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proto"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reorg_fuzz import World, signed  # noqa
from btc import p2wsh, sha256
from driver import invoice_details
from receipts import build_default, build_demand, DEFAULT, OVERDUE, SETTLED, PAID
from watcher import Watcher


def run(depth):
    W = World(window=12, tag=f"rvp{depth}")
    assert W.D.longest_wait == 10
    key = W.user("u"); s = sha256(b"release-secret-1"); n, sig, inv0 = W.D.deposit(key.pub, 50_000, sha256(s), "d")
    p = W.net.node("c").pay(inv0); W.tick()
    # the user prepares a demand (an old coin of its own) and keeps it in its pocket: the keeper cannot see it
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(3)
    demand = build_demand(n, p.secret, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[demand.txid] = (n, sig)
    # the keeper starts the longest payment it allows, to a payee that holds it (a legal thing for a payee to do)
    payee = W.net.node("payee", own_software=True)
    inv = payee.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    T = W.chain.height
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n.hash(), invoice_details(inv)))
    pay = [x for x in W.net.payments if x.payer == "keeper"][-1]
    print(f"[depth {depth}] payment started at tip {T}, expires at {pay.expiry}; window {W.K.window}")
    # a reorg of `depth` blocks. The user's demand is in the new fork, at height T-depth+1. The new fork ends as tall as the old.
    W.chain.rewind(T - depth)
    assert W.chain.submit(demand).ok
    dh = W.chain.get_tx(demand.txid)[1]
    while W.chain.height < T:
        W.blocks(1)
    W.tick()
    print(f"[depth {depth}] after the reorg tip = {W.chain.height} (not lower than {T}); demand at height {dh}; keeper state:",
          W.K.recs[n.hash()].state)
    # the user waits and takes the marker back in the first block it can
    took = None
    while True:
        row = Watcher(W.chain, W.bulletin).judge(demand, dh)
        if row["outcome"] not in ("OPEN", "OVERDUE") or W.chain.height > dh + 40:
            break
        if W.chain.height + 1 >= dh + W.K.window:
            tb = build_default(n, key, (demand.txid, 0, demand.vout[0].value), p2wsh(W.purse_script))
            if W.chain.submit(tb).ok:
                took = W.chain.height
                continue
        W.blocks(1)
    row = Watcher(W.chain, W.bulletin).judge(demand, dh)
    print(f"[depth {depth}] user took the marker back in block {took}; payment state {pay.state} (expiry {pay.expiry}); verdict: {row['outcome']}")
    print(f"[depth {depth}] keeper log tail: {W.D.log[-2:]}")
    return row["outcome"], W


for depth in (0, 1, 2, 3):
    outcome, W = run(depth)
    print(f"  => depth {depth}: {outcome}\n")
