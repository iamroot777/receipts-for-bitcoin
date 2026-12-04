"""The project's own test payments_a_reorg_took_out_go_back_in_one_block, with more than a node takes in a row.

That test says: payments made on request stand in a row; a reorg takes the row out and puts in a demand, kept back, on the note that
was paid last; the keeper puts the row back in one block and its answer is buried before the take-back is valid, at the smallest
window. It tries rows of 2 and 3. A node takes 64 at a time, and three blocks can hold 192. Then the note that was paid last is back
in the chain only in the third block, and the last reorg (hole 29) puts the take-back in.
"""
from common import *


def scene(per_block, window=13):
    W = World(window=window, coins=2, coin=10_000_000)
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note(50_000)
    small = []
    while len(small) < 3 * per_block - 1:
        p, p_sig, p_key, p_s, p_k = W.live_note(100_000)
        specs = [{"user": p_key.pub, "amount": 1_000, "release": sha256(b"%d" % i + p_key.pub)} for i in range(100)]
        kids = W.D.reissue(p.hash(), specs, signed(p_key, "reissue", p, spec_details(specs)))
        W.D.tell(p_s)
        small += [(c, signed(p_key, "withdraw on chain", c, [])) for c, _ in kids]
    row = small[:3 * per_block - 1] + [(n, signed(key, "withdraw on chain", n, []))]
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
    W.blocks(R + 2)
    kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
    W.bulletin[kept.txid] = (n, sig)
    for b in range(3):
        with W.chain.look():
            for c, ask in row[b * per_block:(b + 1) * per_block]:
                W.D.withdraw_on_chain(c.hash(), ask)
            W.D.step()
    top = W.chain.height
    W.chain.rewind(top - R)  # the payments go, and the new blocks hold the demand and nothing else, as in the project's test
    assert W.chain.submit(kept).ok
    W.chain.mine(R)
    W.tick()
    W.answered(kept, within=13)
    paid = W.chain.outputs_to(n.pay_spk())[0][3]
    demanded, answer = W.chain.get_tx(kept.txid)[1], W.chain.spender(kept.txid, 0)[2]
    in_time = W.buried_in_time(n, kept)
    took = W.last_reorg(n, key, kept)
    W.blocks(R + 2)
    print(f"  a row of {3 * per_block:>3} in three blocks: demanded in {demanded}, the fork's tip is {top + 1}; the note is paid again in {paid}, answered in {answer}; "
          f"buried in time: {in_time}; the last reorg puts the take-back in: {took}; verdict {W.verdict(kept)}; audit {W.K.audit()}", flush=True)
    got = W.verdict(kept)
    W.close()
    return got


print(__doc__.split("\n")[0])
assert scene(1) == PAID_EARLIER
assert scene(21) == PAID_EARLIER
assert scene(64) == DEFAULT
