"""03_a_row_dropped.py: the smallest window the proposal allows, 3R + 4, and a payment that stands at the end of a row.

The proposal lets the keeper spend the change of its own payment at once, so payments stand in a row, each spending
the last one's change. A reorg that takes the row out leaves the keeper to put it back in order, a block each on the
chain model. The count in section "Time" ("seen at most R blocks after its own block, paid in the next block") has
no block for that.

One user holds three notes and asks for each to be paid on the chain, one request after the other. Three requests,
three payments in a row, three blocks. A reorg of three blocks takes them out and puts four in: the first holds a
demand on the third note, which the user had signed and kept back, the others nothing. The keeper puts the row back.
Its answer to the demand has to wait until the third payment is buried.

With `python3 03_a_row_dropped.py 14` the window is one block longer.
"""
import sys

from payout import *

R = 3
window = int(sys.argv[1]) if len(sys.argv) > 1 else 3 * R + 4


def play(name, W):
    notes = [W.live_note() for _ in range(3)]
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorg
    W.blocks(R + 2)
    n3, sig3, key3, s3, k3 = notes[2]
    kept = build_demand(n3, k3, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
    W.bulletin[kept.txid] = (n3, sig3)
    for n, sig, key, s, k in notes:  # three requests, between blocks; each payment is a block of its own
        W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, []))
        W.tick()
    T = W.chain.height
    pays = [W.chain.get_tx(W.K.recs[x[0].hash()].payout_at[0])[0] for x in notes]
    row = all((pays[i].vin[0].txid, pays[i].vin[0].vout) == (pays[i - 1].txid, 1) for i in (1, 2))
    how = "each spends the change of the one before" if row else "each spends a buried coin of its own"
    print(f"{name}: three payments in blocks {[where(W, p) for p in pays]}; {how}")
    W.chain.rewind(T - R)  # R blocks out
    assert W.chain.submit(kept).ok
    W.chain.mine(R)  # R + 1 in: the kept-back demand, and nothing else
    assert W.chain.height == T + 1
    W.tick()
    d = where(W, kept)
    t = d + n3.window
    while W.chain.spender(kept.txid, 0) is None and W.chain.height < t + 2:
        W.blocks(1)
    a, answer = answer_of(W, kept)
    print(f"    after the reorg the demand is in block {d} and the payments in blocks {[where(W, p) for p in pays]}")
    print(f"    the answer is in block {a}; the take-back is valid in block {t}; buried in time: {a + R < t}")
    if not a + R < t:
        while W.chain.height < t - 1:
            W.blocks(1)
        tip = W.chain.height
        W.chain.rewind(a - 1)
        take_back = build_default(n3, key3, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        while W.chain.height < t - 1:
            W.chain.mine(1)
        assert W.chain.submit(take_back).ok and W.chain.height == tip + 1 and tip - (a - 1) <= R
        print(f"    a second reorg, {tip - (a - 1)} blocks out and {tip - (a - 1) + 1} in, leaves the answer out and puts the take-back in")
        W.tick()
        W.blocks(R + 3)
    print(f"    verdict: {W.verdict(kept)}; at the note's address: {W.paid_to(n3)} sats; the books' own check: {W.K.audit()}")
    W.close()


print(f"window {window}, R = {R}")
play("the proposal", World2(window=window))
play("today's software", World(window=window))
