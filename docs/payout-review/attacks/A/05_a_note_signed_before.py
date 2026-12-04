"""05_a_note_signed_before.py: a note keeps the window it was signed with (hole 30). The proposal raises the smallest
window the software will start with, from 2R + 3 to 3R + 4, and says nothing of the notes signed before.

Today's software starts with any window from 2R + 3 = 9 blocks up (R = 3). A keeper signs a note with such a
window. Later it chooses a window of 13 for its new notes and starts the proposed software, which is content: it
looks at the keeper's setting. The old note is still owed, and the judge reads the old note's own window.

  1. The old note's user signs a demand and keeps it back.
  2. A reorg of 3 blocks puts the demand in the lowest of 4 new blocks (the reorg of hole 22). The keeper sees it
     3 blocks after its own block, pays in the next, and may answer only when that payment is buried: demand + 8.
  3. With a window of 9, 10 or 11 the answer is not buried 3 deep before the take-back is valid. A second reorg,
     no deeper than 3, leaves the answer out and puts the take-back in (hole 29).

Today's software, given the same note and the same two reorgs, pays in its answer in block demand + 4.
"""
from payout import *

R = 3


def play(name, old_window, proposed):
    W = World(window=old_window)  # today's books and today's software sign the note
    n, sig, key, s, k = W.live_note()
    assert n.window == old_window
    if proposed:
        W.K.window = 3 * R + 4  # the keeper's new setting, for the notes it signs from now on
        W.K.__class__ = Keeper2  # the same books, with rule K7 as the proposal has it
        W.D = Driver2(W.K, W.D.node, W.chain, W.D.coins)  # the proposed software starts, and does not object
        assert W.live_note()[0].window == 13
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
    W.blocks(R + 2)
    kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    W.bulletin[kept.txid] = (n, sig)
    T = W.chain.height
    W.chain.rewind(T - R)
    assert W.chain.submit(kept).ok
    W.chain.mine(R)
    W.tick()
    d, t = where(W, kept), where(W, kept) + n.window
    while W.chain.spender(kept.txid, 0) is None and W.chain.height < t - 1:
        W.blocks(1)
    a, _answer = answer_of(W, kept)
    paid = [h for _t, _v, _val, h in W.chain.outputs_to(n.pay_spk())]
    line = (f"{name}, a note with a window of {old_window}: demand in block {d}, paid in block {paid[0] if paid else None}, "
            f"answer in block {a}, take-back valid in block {t}")
    if a is not None and a + R < t:
        print(line + f": buried in time. Verdict {W.verdict(kept)}")
    else:
        while W.chain.height < t - 1:
            W.blocks(1)
        tip = W.chain.height
        if a is not None:
            W.chain.rewind(a - 1)
        take_back = build_default(n, key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        while W.chain.height < t - 1:
            W.chain.mine(1)
        took = W.chain.submit(take_back).ok
        out = tip - (a - 1) if a is not None else 0
        assert took and out <= R and W.chain.height == (tip + 1 if a is not None else t)
        W.tick()
        W.blocks(R + 3)
        print(line + f": NOT buried in time. A reorg of {out} out and {out + 1} in puts the take-back in. Verdict "
              f"{W.verdict(kept)}, with {W.paid_to(n)} sats at the note's address")
    assert W.K.audit() == []
    W.close()


for old_window in (9, 10, 11, 12):
    play("the proposal", old_window, True)
for old_window in (9, 10, 11, 12):
    play("today's software", old_window, False)
