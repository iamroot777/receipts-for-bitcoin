"""A crowd of demands with small markers, in one block, and an honest user's paid note ends in a default.

An answer whose marker is too small takes two places in the row of 64 that a node takes (the small coin and the answer), so the
keeper gives at most 32 such answers in a block, the demand whose window ends first before the others. Somebody who holds one
ended note of 1,000 sats posts a few hundred demands on it, with the smallest marker the keeper's notes allow, in one block shortly
before an honest user's demand (two blocks before it, here). The honest user's note is paid at once. Its answer also needs a small coin, stands behind the
crowd, and does not get into a block before the window is over.
"""
from common import *


def scene(crowd, window=13, marker=500, honest_marker=500, marker_min=500):
    W = World(window=window, marker_min=marker_min)  # eight coins of 1,000,000
    R, spk = W.D.reorg_depth, p2wsh(W.purse_script)
    z, z_sig, z_key, z_s, z_k = W.live_note(1_000)
    W.D.tell(z_s)  # the attacker's one note, which has ended
    h, h_sig, h_key, h_s, h_k = W.live_note(50_000)
    coins, left = [], crowd
    while left:
        now = min(left, 250)
        split = pay_plain([(spk, 3_000)] * now, W.chain.faucet(spk, 3_160 * now + 10_000), W.purse, W.purse_script, spk)
        assert W.chain.submit(split).ok
        coins += [(split.txid, i, 3_000) for i in range(now)]
        left -= now
    mine = W.chain.faucet(spk, 100_000)
    W.blocks(R + 1)
    had = W.D._can_spend()
    if crowd:
        with W.chain.block():
            for c in coins:
                assert W.chain.submit(build_demand(z, z_k, c, W.purse, W.purse_script, spk, marker_value=marker)).ok
        W.look()  # the keeper looks at that block, and its first answers are in the next; the honest demand goes in with them
    d = W.demand(h, h_sig, h_k, coin=mine, marker_value=honest_marker)
    demanded = W.chain.get_tx(d.txid)[1]
    while W.chain.spender(d.txid, 0) is None:
        before = W.chain.height
        if before + 1 >= demanded + window and W.take_back(h, h_key, d):
            break
        W.look()
        if W.chain.height == before:
            W.chain.mine(1)
    paid = [x[3] for x in W.chain.outputs_to(h.pay_spk())]
    print(f"  {crowd:>4} demands with markers of {marker} sats first; the honest user's marker holds {honest_marker}: demanded in block {demanded}, paid in "
          f"{paid}, verdict {W.verdict(d)}; the keeper could still spend {W.D._can_spend():,} of {had:,} sats; audit {W.K.audit()}", flush=True)
    got = W.verdict(d)
    W.close()
    return got


print(__doc__.split("\n")[0])
assert scene(0) == PAID_EARLIER
assert scene(420) == DEFAULT
assert scene(420, honest_marker=1_500) == PAID_EARLIER  # a marker that carries its own answer hangs on nothing
