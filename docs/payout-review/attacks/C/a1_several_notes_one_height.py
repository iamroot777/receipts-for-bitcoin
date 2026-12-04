"""Item 4: several notes whose Lightning payments end at the same height, each with a demand a reorg put
below the payments' start. Counted on the chain model, where every transaction is a block.
usage: python3 a1_several_notes_one_height.py [k] [lag]   (lag: blocks before the keeper hears the failure)
"""
import sys
from pworld import *

def run(k, lag, window=24, settle=0, verbose=False, lots=True):
    W = pworld(window=window, settle_margin=settle, coins=8 if lots else 1)
    R = W.D.reorg_depth
    L = W.D.longest_wait_for(window)
    W.net.late = lag  # the keeper's node reports a failure `lag` blocks after the height
    held = [W.live_note(amount=50_000) for _ in range(k)]
    coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in held]
    W.blocks(8)
    kept = []
    for (n, sig, key, s, tk), coin in zip(held, coins):
        d = build_demand(n, tk, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
        W.bulletin[d.txid] = (n, sig); kept.append(d)
    own = W.net.node("own", own_software=True)
    S = W.chain.height
    for n, sig, key, s, tk in held:
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=L)
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    W.chain.rewind(S - R)
    for d in kept:
        assert W.chain.submit(d).ok
    while W.chain.height <= S:
        W.chain.mine(1)
    W.tick()
    # the payments run out: nobody decides
    takes = [build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script))
             for (n, sig, key, s, tk), d in zip(held, kept)]
    until = max(W.chain.get_tx(d.txid)[1] for d in kept) + window + 6
    while W.chain.height < until:
        for d, tb in zip(kept, takes):
            if W.chain.spender(d.txid, 0) is None:
                W.chain.submit(tb)   # tries at every block
        W.blocks(1)
    W.blocks(R + 2)
    v = [W.verdict(d) for d in kept]
    W.close()
    return L, v

if __name__ == "__main__":
    for k in (1, 2, 3, 4):
        for lag in (0, 1):
            L, v = run(k, lag)
            print(f"k={k} lag={lag} L={L}: {v}")
