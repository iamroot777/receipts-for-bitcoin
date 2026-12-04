"""many_at_once.py: demands on several notes at once, a keeper with one coin, at the smallest window the proposal
runs with (3R + 4 = 13). Each demand is signed and kept back, then a reorg of the kind defined puts as many as
fit into its new fork (R + 1 blocks), below the tip the keeper saw. The keeper pays them one after another from
the change. On the chain model every transaction is a block, so the payments, and then the answers, take a block
each. The question is only whether the arithmetic of section 5 still holds when it does.
"""
from proposal import world


def run(k, order):
    from proposal import Proposed
    Proposed.ORDER = order
    W, g = world(window=13, coins=1)
    R = W.D.reorg_depth
    notes = [W.live_note() for _ in range(k)]
    coins = [W.chain.faucet(g["p2wsh"](W.purse_script), 100_000) for _ in notes]
    W.blocks(R + 1)
    kept = []
    for (n, sig, key, s, tag), c in zip(notes, coins):
        d = g["build_demand"](n, tag, c, W.purse, W.purse_script, g["p2wsh"](W.purse_script))
        W.bulletin[d.txid] = (n, sig)
        kept.append(d)
    top = W.chain.height
    W.chain.rewind(top - R)
    assert k <= R + 1, "one reorg of the kind defined puts at most R + 1 blocks in"
    for d in kept:
        assert W.chain.submit(d).ok
    while W.chain.height <= top:
        W.chain.mine(1)
    W.tick()
    takes = [g["build_default"](n, key, (d.txid, 0, d.vout[0].value), g["p2wsh"](W.purse_script))
             for (n, sig, key, s, tag), d in zip(notes, kept)]
    last = max(W.chain.get_tx(d.txid)[1] for d in kept) + 13 + 2
    while W.chain.height < last:
        for d, t in zip(kept, takes):
            if W.chain.spender(d.txid, 0) is None:
                W.chain.submit(t)
        W.blocks(1)
    late = [(W.chain.get_tx(d.txid)[1], W.chain.spender(d.txid, 0)[2]) for d in kept]
    print(f"{k} demands, order {order}: verdicts {[W.verdict(d) for d in kept]}; (demand, answer) heights {late}; "
          f"answers buried R deep before the take-back: {sum(a + R < dh + 13 for dh, a in late)} of {k}")
    W.close()


for k in (2, 3, 4):  # R + 1 = 4 is the most one reorg of the kind defined can put in
    for order in ("deadline", "seen"):
        run(k, order)
