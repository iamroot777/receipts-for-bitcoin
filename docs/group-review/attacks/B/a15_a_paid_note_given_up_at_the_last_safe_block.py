"""At the last safe block the keeper gives up a note that it has paid.

The page: "If that does not happen in time, it answers at the last safe block with what it has. A note it cannot pay then costs it a default on that note."
What it has, by rule K7, is what is buried 3 deep. A note that was paid one or two blocks ago is not in that. It can be paid and its demand answered before
the take-back is valid, and the answer at the last safe block makes a default of it for good: the marker is spent.

A demand alone has no such block. The same keeper, as late for the same reason, waits for the burial and answers before the window is over. It needs a reorg
on top to lose.

  1. A note has a payment over Lightning under way, with the longest wait there is. A reorg of 3 puts the demand below the payment's start (hole 22).
  2. The keeper hears `late` blocks late that the payment is over. (One block late is what the count has to spare, SPEC 15.)
  3. It pays the note in the next block.
Or, with a keeper that is never late: a second reorg of 3 blocks takes that payment out, and the miner leaves it out of the 4 new ones (SPEC 12.11). The
same two reorgs do not hurt a demand alone.
"""
from group_keeper import *
from driver_tests import invoice_details


def run(late, grouped, waits=False, reorg=False):
    reorged = reorg
    W = GroupWorld(window=20, coins=8)
    W.D.wait_for_what_is_paid = waits
    R, spk = W.D.reorg_depth, p2wsh(W.purse_script)
    others, x = [W.live_note() for _ in range(9)], W.live_note()
    coin = W.chain.faucet(spk, 1_000_000)
    W.blocks(R + 2)
    g, d = W.build_group(others + [x], coin=coin) if grouped else (None, build_demand(x[0], x[4], coin, W.purse, W.purse_script, spk))
    W.bulletin[d.txid] = x[:2]
    own = W.net.node("x's own node", own_software=True)
    inv = own.invoice(x[0].amount, payment_hash=x[0].release, final_wait=W.D.longest_wait)
    W.D.withdraw(x[0].hash(), inv, signed(x[2], "withdraw", x[0], invoice_details(inv)))
    W.chain.rewind(W.chain.height - R)
    assert W.chain.submit(d).ok
    at = W.chain.height
    W.chain.mine(R)
    W.net.late = late
    W.tick()
    while W.chain.spender(d.txid, 0) is None and W.chain.height < at + 20:
        W.blocks(1)
        put = W.K.recs[x[0].hash()].payout_at
        if reorg and put and W.chain.get_tx(put[0])[1] == W.chain.height - 2:  # the payment is in the third block from the top
            W.chain.rewind(W.chain.height - 3)
            W.chain.mine(4)
            W.tick()
            reorg = False
    W.blocks(2)
    paid, spent = W.chain.outputs_to(x[0].pay_spk())[0][3] - at, W.chain.spender(d.txid, 0)[2] - at
    v = W.verdicts([x], d)[0] if grouped else W.verdict(d)
    rest = set(W.verdicts(others, d)) if grouped else set()
    print(f"  {'never late, and a second reorg of 3 leaves the payment out' if reorged else f'heard {late} blocks late'}, {('in a list' + (', and the keeper waits for what is paid' if waits else '')) if grouped else 'alone':50}: x is paid in block {paid} after the demand, the answer is in block "
          f"{spent}, the take-back is valid in 20: {v}" + (f". The other nine: {', '.join(rest)}" if rest else ""))
    W.close()
    return v


for late in (0, 1, 2, 3, 4):
    alone, group, fixed = run(late, False), run(late, True), run(late, True, waits=True)
    assert alone in GOOD and fixed in GOOD and (group in GOOD) == (late < 2)
assert run(0, False, reorg=True) in GOOD and run(0, True, reorg=True) not in GOOD and run(0, True, waits=True, reorg=True) in GOOD
