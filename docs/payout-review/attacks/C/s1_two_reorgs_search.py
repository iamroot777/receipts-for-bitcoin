"""Search: plain demand (no Lightning), window = 3R+4 (the least the proposal runs with). A miner/user makes one reorg that puts
a kept-back demand as low as it can (depth r1), then ONE more reorg (depth r2, at any later tip t2) that leaves out whatever
the keeper put in last and puts the take-back in as soon as it is valid. Any DEFAULT?  usage: s1 [R]"""
import sys, itertools
from pworld import *

def scenario(R, r1, t2, r2, lead):
    window = 3 * R + 4
    W = pworld(window=window, reorg_depth=R)
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)
    W.blocks(4)
    if lead:
        pass
    pocket = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script)); W.bulletin[pocket.txid] = (n, sig)
    for _ in range(lead): W.blocks(1)
    top = W.chain.height
    W.chain.rewind(top - r1)
    assert W.chain.submit(pocket).ok
    while W.chain.height <= top: W.chain.mine(1)
    W.tick()
    d = W.chain.get_tx(pocket.txid)[1]; valid_at = d + window
    tb = build_default(n, key, (pocket.txid, 0, pocket.vout[0].value), p2wsh(W.purse_script))
    # run to tip t2 (relative to d), then reorg r2 blocks
    while W.chain.height < d + t2: W.blocks(1)
    tip = W.chain.height
    W.chain.rewind(tip - r2)
    took = False
    while W.chain.height <= tip:
        if W.chain.height + 1 >= valid_at and not took and W.chain.submit(tb).ok: took = True
        else: W.chain.mine(1)
    if W.chain.height + 1 >= valid_at and not took and W.chain.spender(pocket.txid, 0) is None and W.chain.submit(tb).ok: took = True
    W.tick()
    while not took and W.chain.height < valid_at + 3:
        W.blocks(1)
    W.blocks(R + 2)
    out = W.verdict(pocket)
    W.close()
    return out, d, tip

R = int(sys.argv[1]) if len(sys.argv) > 1 else 3
bad = 0; n = 0
for r1, t2, r2 in itertools.product(range(1, R + 1), range(0, 3 * R + 6), range(1, R + 1)):
    try:
        out, d, tip = scenario(R, r1, t2, r2, 0)
    except AssertionError as e:
        continue
    n += 1
    if out not in ("PAID EARLIER", "SETTLED", "PAID", "VOID"):
        bad += 1
        print("DEFAULT-like:", out, dict(R=R, r1=r1, t2=t2, r2=r2, d=d, tip=tip))
print(f"R={R}: {n} scenarios, {bad} bad")
