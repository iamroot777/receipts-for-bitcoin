"""Search: one held Lightning payment at its longest allowed wait L, a kept-back demand put below its start by a reorg of
depth r1, then ONE more reorg (depth r2, at tip d+t2) that leaves out what the keeper put last and puts the take-back in.
Also: the keeper's node reports a failure `lag` blocks late (lag <= 1 is what the formula's 'one to spare' allows).
usage: s2 [R] [window_extra]   window = 3R+4+extra"""
import sys, itertools
from pworld import *

def scenario(R, extra, r1, t2, r2, lag, one_more=True):
    window = 3 * R + 4 + extra
    W = pworld(window=window, reorg_depth=R)
    L = W.D.longest_wait
    W.net.late = lag
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(4)
    pocket = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script)); W.bulletin[pocket.txid] = (n, sig)
    own = W.net.node("own", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=L)
    S = W.chain.height
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    top = W.chain.height
    W.chain.rewind(top - r1)
    assert W.chain.submit(pocket).ok
    while W.chain.height <= top: W.chain.mine(1)
    W.tick()
    d = W.chain.get_tx(pocket.txid)[1]; valid_at = d + window
    tb = build_default(n, key, (pocket.txid, 0, pocket.vout[0].value), p2wsh(W.purse_script))
    while W.chain.height < d + t2: W.blocks(1)
    tip = W.chain.height
    W.chain.rewind(tip - r2)
    took = False
    while W.chain.height <= tip:
        if W.chain.height + 1 >= valid_at and not took and W.chain.submit(tb).ok: took = True
        else: W.chain.mine(1)
    if one_more and W.chain.height + 1 >= valid_at and not took and W.chain.submit(tb).ok: took = True  # the block AFTER the fork
    W.tick()
    while not took and W.chain.height < valid_at + 2:
        if one_more and W.chain.height + 1 >= valid_at and W.chain.spender(pocket.txid, 0) is None and W.chain.submit(tb).ok: took = True
        W.blocks(1)
    W.blocks(3 * R + 3)
    out = W.verdict(pocket); W.close()
    return out, d, tip, L

ONE_MORE = (sys.argv[3] != 'strict') if len(sys.argv) > 3 else True
R = int(sys.argv[1]) if len(sys.argv) > 1 else 3
extra = int(sys.argv[2]) if len(sys.argv) > 2 else 0
bad = n = 0
for lag in (0, 1):
    for r1, t2, r2 in itertools.product(range(1, R + 1), range(0, 8 * R + 8), range(1, R + 1)):
        try:
            out, d, tip, L = scenario(R, extra, r1, t2, r2, lag, ONE_MORE)
        except (AssertionError, Refused) as e:
            continue
        n += 1
        if out not in ("PAID EARLIER", "SETTLED", "PAID", "VOID"):
            bad += 1
            if bad <= 8: print("BAD:", out, dict(R=R, extra=extra, r1=r1, t2=t2, r2=r2, lag=lag, d=d, tip=tip, L=L))
print(f"R={R} extra={extra}: {n} scenarios, {bad} bad")
