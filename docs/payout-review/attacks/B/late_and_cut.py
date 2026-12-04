"""late_and_cut.py: the spare block of PAYOUT.md section 5, spent twice on the chain model.

The proposal keeps one block more than its count. Two things can each want it:
  - a keeper that hears of a failed payment only at the next block (here: the stand-in's `late` = 1, settle 0);
  - a marker too small for its answer, so a cut comes before the answer. On the model every transaction is a
    block, so payment, cut and answer are three blocks where the count has two.
A Lightning payment held to its longest wait, its demand put below its start by a reorg (hole 22). The script
prints whether the answer is buried R deep before the take-back is valid, for each of the four combinations,
and then, for the worst one, makes the second reorg of hole 29.
"""
from proposal import world


def run(late, small, second_reorg=False):
    W, g = world(window=13, marker_min=700 if small else 1500)
    W.net.late = late
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(g["p2wsh"](W.purse_script), 100_000)
    W.blocks(5)
    pocket = g["build_demand"](n, k, coin, W.purse, W.purse_script, g["p2wsh"](W.purse_script),
                               marker_value=700 if small else None)
    W.bulletin[pocket.txid] = (n, sig)
    own = W.net.node("own", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    S = W.chain.height
    W.D.withdraw(n.hash(), inv, g["signed"](key, "withdraw", n, g["invoice_details"](inv)))
    W.chain.rewind(S - R)
    assert W.chain.submit(pocket).ok
    W.chain.mine(R)
    W.tick()
    d = W.chain.get_tx(pocket.txid)[1]
    valid = d + n.window
    take = g["build_default"](n, key, (pocket.txid, 0, pocket.vout[0].value), g["p2wsh"](W.purse_script))
    while W.chain.spender(pocket.txid, 0) is None and W.chain.height < valid + 1:
        W.chain.submit(take)
        W.blocks(1)
    sp = W.chain.spender(pocket.txid, 0)
    a = sp[2]
    if second_reorg and a + R >= valid:
        tip = max(W.chain.height, valid - 1)
        while W.chain.height < tip:
            W.blocks(1)
        W.chain.rewind(a - 1)
        while W.chain.height <= tip:
            if not (W.chain.height + 1 >= valid and W.chain.submit(take).ok):
                W.chain.mine(1)
        W.tick()
    W.blocks(R + 2)
    print(f"late={late} small marker={small}: start {S}, demand {d}, payment {W.chain.get_tx(W.D.payment_of[n.hash()].txid)[1]}, "
          f"answer {a}, take-back valid {valid}; buried R deep before: {a + R < valid}"
          + (f"; after a second reorg: {W.verdict(pocket)}" if second_reorg else f"; verdict {W.verdict(pocket)}"))
    W.close()


for late in (0, 1):
    for small in (False, True):
        run(late, small)
run(1, True, second_reorg=True)
