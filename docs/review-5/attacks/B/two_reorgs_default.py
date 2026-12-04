"""two_reorgs_default.py: two reorgs, each no deeper than the keeper's software is built for, default an honest keeper.

Rule D5 keeps `reorg_depth` blocks back from a Lightning payment's wait, so that a reorg that puts a
demand into a block below the payment's start (hole 22) still leaves the keeper time to pay on the
chain. That margin is counted once. After that first reorg the keeper's paying answer lands two
blocks before the user's take-back becomes valid. A second reorg, shallower than the first, removes
the answer's block and carries the user's take-back instead.

Every fork here is one block longer than the blocks it replaces: the usual shape of a reorg won by a
miner who is one block ahead. The reorgs disconnect 3 and 2 blocks (and, in the variant, 3 and 3);
the keeper is built for 3. The keeper is awake at every block: it looks after every block, as in
driver_tests.py.

Run from anywhere:  python3 attacks/two_reorgs_default.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import World, signed  # noqa: E402

from btc import p2wsh  # noqa: E402
from driver import invoice_details  # noqa: E402
from keeper import ON_CHAIN  # noqa: E402
from receipts import DEFAULT, OPEN, PAID, build_demand  # noqa: E402


def run(first_reorg: bool, second_depth: int, window: int = 12):
    """Returns (verdict, detail, facts) for one run."""
    W = World(window=window, tag=f"two-reorgs-{first_reorg}-{second_depth}-{window}")
    R = W.D.reorg_depth
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's coin, older than any reorg below
    W.blocks(8)
    pocket = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, kept back
    W.bulletin[pocket.txid] = (n, sig)
    payee = W.net.node("a payee that holds", own_software=True)  # the user's own node: it holds, then lets it run out
    inv = payee.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    started = W.chain.height
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    if first_reorg:
        # Reorg 1 (hole 22's): disconnect R blocks, connect R + 1. The pocketed demand goes first.
        W.chain.rewind(started - R)
        assert W.chain.submit(pocket).ok
        W.chain.mine(R)  # R + 1 blocks in the new fork in all
        assert W.chain.height == started + 1
    else:
        W.blocks(1)
        assert W.chain.submit(pocket).ok  # the demand comes in the block after the payment started
    W.tick()
    d = W.chain.get_tx(pocket.txid)[1]
    while W.chain.spender(pocket.txid, 0) is None:
        assert W.chain.height < d + window, "the keeper never answered"
        W.blocks(1)
    answer, _i, a = W.chain.spender(pocket.txid, 0)
    facts = {"payment started": started, "demand at": d, "answer at": a, "take-back valid from": d + window,
             "verdict before reorg 2": W.verdict(pocket), "state": W.K.recs[n.hash()].state}
    # The honest chain grows until the answer is `second_depth` blocks deep, then reorg 2:
    # disconnect `second_depth` blocks (the answer's and those on top), connect one more than that.
    W.blocks(second_depth - 1)
    tip = W.chain.height
    assert tip == a + second_depth - 1
    W.chain.rewind(a - 1)
    new_fork = second_depth + 1
    take_back = W.take_back_tx(n, key, pocket)
    put_in = False
    for i in range(new_fork):  # the miner's fork: empty blocks, and the take-back as soon as it is valid
        if not put_in and W.chain.submit(take_back).ok:
            put_in = True
        else:
            W.chain.mine(1)
    facts.update({"reorg 2 disconnected": tip - (a - 1), "reorg 2 connected": W.chain.height - (a - 1),
                  "take-back in the new fork": put_in})
    W.tick()  # the keeper looks at the new chain at once
    W.blocks(3)
    row = W.verdict_row(pocket)
    facts.update({"paid to the note's address after": W.paid_to(n), "note amount": n.amount,
                  "keeper's books": W.K.recs[n.hash()].state, "audit": W.K.audit(),
                  "driver broke": [line for line in W.D.log if "broke" in line]})
    W.close()
    return row["outcome"], row["detail"], facts


if __name__ == "__main__":
    for first_reorg, depth in ((True, 2), (True, 3), (False, 3)):
        outcome, detail, facts = run(first_reorg, depth)
        print(f"first reorg: {first_reorg}, second reorg disconnects {depth} and connects {depth + 1}")
        for key_, value in facts.items():
            print(f"    {key_}: {value}")
        print(f"    VERDICT: {outcome}: {detail}")
        print()
