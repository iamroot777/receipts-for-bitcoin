"""10_the_spare_block.py: section "Time" of the proposal, counted out block by block on the chain model, for one note.

The count: a payment over Lightning starts at height S and may stay locked L = window - 3 - 3R blocks. A reorg puts
the demand at S - R + 1. The payment fails at S + L. The keeper's payment is in block S + L + 1, buried at
S + L + 1 + R. The answer is in block S + L + 2 + R and buried at S + L + 2 + 2R. "The rule keeps one block more."

Two things each use a block, and neither is in the count:

  late   the keeper hears that the payment failed only when the next block comes.
  cut    the marker is too small to carry its answer, so the keeper "first cuts a small coin off with a transaction
         of its own". On the chain model that transaction is a block. Cut when the answer is due, it comes between
         the burial and the answer. (Cut when the demand is first seen, it costs the answer nothing.)

Either alone is covered by the block the rule keeps. Both together are not, and then the reorg of hole 29 puts the
take-back in. The note of today's software is paid in its answer, so neither costs it a block.
"""
from payout import *

R = 3


class LateWorld2(World2):
    def tick(self):  # the keeper's software looks before its Lightning node has seen the block
        seen = None
        while seen != self.chain.height:
            seen = self.chain.height
            self.D.step()
            self.net.on_block()


class LateWorld(World):
    tick = LateWorld2.tick


def play(name, W, small_marker):
    n, sig, key, s, k = W.live_note()
    coin = W.chain.faucet(p2wsh(W.purse_script), 100_000)  # the user's, older than the reorgs
    W.blocks(R + 2)
    kept = build_demand(n, k, coin, W.purse, W.purse_script, p2wsh(W.purse_script),
                        marker_value=n.marker_min if small_marker else None)
    W.bulletin[kept.txid] = (n, sig)
    own = W.net.node("the user's own node", own_software=True)
    inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
    S = W.chain.height
    W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    W.chain.rewind(S - R)  # the reorg of hole 22
    assert W.chain.submit(kept).ok
    W.chain.mine(R)
    W.tick()
    d, t = where(W, kept), where(W, kept) + n.window
    assert d == S - R + 1
    while W.chain.spender(kept.txid, 0) is None and W.chain.height < t + 2:
        W.blocks(1)
    a, _answer = answer_of(W, kept)
    paid = [h for _t, _v, _val, h in W.chain.outputs_to(n.pay_spk())]
    line = (f"{name}: S = {S}, wait {W.D.longest_wait}; demand {d}, paid {paid[0] if paid else None}, answer {a}, "
            f"take-back valid {t}")
    if a is not None and a + R < t:
        while W.chain.height < t - 1:
            W.blocks(1)
        W.chain.rewind(t - 1 - R)  # the reorg of hole 29, as deep as the software is built for: it does not reach the answer
        import receipts
        usual, receipts.FEE = receipts.FEE, min(receipts.FEE, kept.vout[0].value // 2)
        take_back = build_default(n, key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))
        receipts.FEE = usual
        W.chain.mine(R)
        assert not W.chain.submit(take_back).ok, "the take-back went in"
        W.tick()
        print(line + f"; buried in time ({t - a - R - 1} to spare). A reorg of {R} blocks at the last moment does not "
              f"reach it: {W.verdict(kept)}")
    else:
        while W.chain.height < t - 1:
            W.blocks(1)
        tip = W.chain.height
        W.chain.rewind(a - 1)
        import receipts
        usual, receipts.FEE = receipts.FEE, min(receipts.FEE, kept.vout[0].value // 2)  # a small marker pays a small fee;
        take_back = build_default(n, key, (kept.txid, 0, kept.vout[0].value), p2wsh(W.purse_script))  # the model has no fee rule
        receipts.FEE = usual
        while W.chain.height < t - 1:
            W.chain.mine(1)
        assert W.chain.submit(take_back).ok and W.chain.height == tip + 1 and tip - (a - 1) <= R
        W.tick()
        W.blocks(R + 3)
        print(line + f"; NOT buried in time. A reorg of {tip - (a - 1)} out, {tip - (a - 1) + 1} in: {W.verdict(kept)}, "
              f"with {W.paid_to(n)} sats at the note's address")
    assert W.K.audit() == []
    W.close()


window = 20
play("the proposal, as counted                         ", World2(window=window), False)
play("the proposal, late                               ", LateWorld2(window=window), False)
play("the proposal, small marker, cut when first seen  ", World2(window=window, marker_min=500, cut="early"), True)
play("the proposal, small marker, cut when answer is due", World2(window=window, marker_min=500, cut="late"), True)
play("the proposal, late, cut when first seen          ", LateWorld2(window=window, marker_min=500, cut="early"), True)
play("the proposal, late, cut when answer is due       ", LateWorld2(window=window, marker_min=500, cut="late"), True)
play("today's software, late, small marker             ", LateWorld(window=window, marker_min=500), True)
# A payee gone silent (SPEC section 15): the payment is over two blocks after its height, and the keeper kept two back.
W = World2(window=window, settle_margin=2)
W.net.late = 2
play("the proposal, a payee silent for 2 blocks, 2 kept ", W, False)
W = LateWorld2(window=window, settle_margin=2)
W.net.late = 2
play("the proposal, the same, and late                  ", W, False)
