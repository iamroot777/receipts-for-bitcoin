"""02_many_notes_at_once.py: several notes fall due in one look. On the chain model a transaction is a block, and the
proposal makes two transactions for every forced payment where today's software makes one.

One user holds m notes. It asks for a withdrawal over Lightning of each, to a node of its own, with the longest wait
the keeper allows, and lets every payment run out. It demands each note. The keeper holds eight coins of 1,000,000
sats and each note is 50,000: it holds enough, as section "What must be true" defines enough, many times over.

  reorg=False  the demands are posted in the blocks after the payments started. No reorg moves them.
  reorg=True   the reorg of hole 22: R blocks out, R + 1 in, and the first R + 1 demands, signed and kept back, in
               them. The other demands are posted after it.

For every demand it prints the block of the demand, of the keeper's payment, of its answer, and the block in which the
take-back is valid. "buried in time" is what the proposal promises: answer + R < take-back (as proto/driver_tests.py
asserts it for today's software). Where that fails, the last step is the reorg of hole 29: no deeper than R, one
block longer, the answer left out and the take-back put in.

The same moves are then made against today's software (proto/driver.py), with its own longest wait.
"""
import sys

from payout import *

R = 3


def play(make_world, window, m, reorg, swap=True, quiet=False, **how):
    W = make_world(window=window, **how)
    notes = [W.live_note() for _ in range(m)]
    coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in notes]  # the user's, older than any reorg below
    W.blocks(R + 2)
    demands = []
    for (n, sig, key, s, k), coin in zip(notes, coins):
        d = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))  # signed, and kept back
        W.bulletin[d.txid] = (n, sig)
        demands.append(d)
    own = W.net.node("the user's own node", own_software=True)  # it holds every payment, and lets it run out
    S = W.chain.height
    for n, sig, key, s, k in notes:
        inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
        W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    assert all(W.K.recs[x[0].hash()].state == PAYING for x in notes), "every payment started: the keeper held enough"
    first = demands[:R + 1] if reorg else []
    if reorg:
        W.chain.rewind(S - R)
        for d in first:
            assert W.chain.submit(d).ok
        while W.chain.height <= S:
            W.chain.mine(1)
        W.tick()
    for d in demands[len(first):]:
        assert W.chain.submit(d).ok  # posted in the open, one block each: the keeper sees each and waits (rule K9)
        W.tick()
    while any(W.K.recs[x[0].hash()].state == PAYING for x in notes):
        W.blocks(1)  # the keeper's look is one call: it hands over everything that is due, a block each
    guard = 0
    while any(W.chain.spender(d.txid, 0) is None for d in demands) and guard < 4 * window:
        W.blocks(1)
        guard += 1
    rows, weakest = [], None
    for (n, sig, key, s, k), d in zip(notes, demands):
        dh, (ah, ans) = where(W, d), answer_of(W, d)
        paid = [h for _t, _v, _val, h in W.chain.outputs_to(n.pay_spk())]
        t = dh + n.window
        rows.append((n.label, dh, paid[0] if paid else None, ah, t, ah is not None and ah + R < t, ah is not None and ah < t))
        if ah is not None and not ah + R < t and ah < t and W.chain.height <= t - 1:
            weakest = (n, sig, key, d, ah, t)  # the last such answer: the chain has not yet grown past it
    late = [r for r in rows if not r[6]]
    not_buried = [r for r in rows if not r[5]]
    if not quiet:
        print(f"    the payments started at height {S} with a wait of {W.D.longest_wait}, and ran out at height "
              f"{S + W.D.longest_wait}")
        for label, dh, ph, ah, t, buried, in_time in rows:
            print(f"    {label:8} demand {dh}  payment {ph}  answer {ah}  take-back valid {t}  "
                  f"{'buried in time' if buried else 'in the chain in time, NOT buried in time' if in_time else 'NOT in the chain when the take-back is valid'}")
    verdict = None
    if weakest and swap:
        n, sig, key, d, ah, t = weakest
        while W.chain.height < t - 1:
            W.blocks(1)
        tip = W.chain.height
        W.chain.rewind(ah - 1)  # the reorg of hole 29: the answer's block and those after it, at most R
        assert tip - (ah - 1) <= R
        take_back = build_default(n, key, (d.txid, 0, d.vout[0].value), p2wsh(W.purse_script))
        while W.chain.height < t - 1:
            W.chain.mine(1)
        assert W.chain.submit(take_back).ok
        assert W.chain.height == tip + 1, "the new fork is one block longer than what it took away"
        W.tick()
        W.blocks(R + 4)
        verdict = W.verdict(d)
        if not quiet:
            print(f"    a reorg of {tip - (ah - 1)} blocks, {tip - (ah - 1) + 1} in, leaves the answer to {n.label} out and puts "
                  f"the take-back in: {verdict}; the books' own check: {W.K.audit()}")
            print(f"    what the chain holds at that note's address: {W.paid_to(n)} sats")
    W.close()
    return len(not_buried), len(late), verdict


def today(window, coins=8, **_):
    return World(window=window, coins=coins)


def proposal(window, coins=8, **how):
    return World2(window=window, coins=coins, **how)


if __name__ == "__main__":
    print("How many notes at once, for each window, before an answer is not buried in time (chain model, R = 3):")
    print("    window  reorg of hole 22   proposal, work in the order found   proposal, payments first   today")
    for window in (15, 20, 24, 30):
        for reorg in (False, True):
            least = {}
            for name, make, how in (("found", proposal, dict(order="as found")), ("first", proposal, dict(order="payments first")),
                                    ("today", today, {})):
                least[name] = None
                for m in range(1, 17):
                    try:
                        nb, late, _ = play(make, window, m, reorg, swap=False, quiet=True, coins=max(8, m + 1), **how)
                    except Refused:
                        break  # the wait allowed is shorter than the moves need
                    if nb:
                        least[name] = (m, late)
                        break
            def show(x):
                return "none up to 16" if x is None else f"{x[0]} notes" + (f" ({x[1]} answers not even in the chain in time)" if x[1] else "")
            print(f"    {window:6}  {'yes' if reorg else 'no ':16}   {show(least['found']):34}  {show(least['first']):24}  {show(least['today'])}")
    print()
    print("One case in full. Window 24, 9 notes, no reorg until the last step. The proposal, work in the order found:")
    play(proposal, 24, 9, False, coins=10, order="as found")
    print("The same against today's software (its longest wait is 16 blocks; it has a coin for every payment):")
    play(today, 24, 9, False, coins=10)
    print()
    print("Window 15, 6 notes, the reorg of hole 22 first. The proposal:")
    play(proposal, 15, 6, True, coins=8, order="as found")
    print("The same against today's software:")
    play(today, 15, 6, True, coins=8)
