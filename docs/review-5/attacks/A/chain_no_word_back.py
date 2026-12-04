"""chain_no_word_back.py: rule D8 is kept for a payout's first sending, and in no other place that sends.

Run on the chain model, with the project's own World from driver_tests.py (copied, not changed),
and a chain that loses one reply on purpose, as the project's own test of rule D8 does
(a_transaction_handed_over_with_no_word_back_counts_as_sent).

Rule D8: "A transaction that was handed to the chain, with no word back, counts as sent." That is
kept where a note is first paid (driver.MaybeSent). It is not kept here:

  1. driver._answer, an answer that shows a pointer or a secret.
     - marker and ride pay for the answer (`short <= 0`): chain.submit is called bare. If it raises,
       the answer may be in the chain, and the software has no record of it at all.
     - a coin of the keeper's helps (`short > 0`): MaybeSent is caught, logged, and nothing is recorded.
     Either way the coin that the answer made is never added to `rides`. The answer rode on the
     newest coin of its payout and spent it. For the next demand on the same note `_ride` finds no
     coin that is in the chain and unspent, returns None, and the next pointer goes out with no
     ride while the payout is not buried. That is the state hole 21 was closed to prevent.

  2. driver._pay_again, the second payment of a note after a reorg: chain.submit is called bare.
     If it raises after the node took the payment, the payment is in the chain and in no record.
     The books still say "paying on chain", and their plan for every later demand on the note is
     "wait: my on-chain payout of this note is not confirmed yet", for ever.

Scene 1 is built for reorgs of 6 blocks, as the project's test of hole 24 is: on the chain model
one transaction is one block, so its six transactions need six blocks. A Bitcoin block holds many
transactions, so the same steps need fewer blocks there. That is argued, not run.
Scene 2 uses the default, 3 blocks.

Both scenes need the node to lose a reply at one moment. An attacker cannot make that happen.
What is shown is what the keeper's software does when it does happen.

    cd DIR/attacks && python3 chain_no_word_back.py
"""
import fuzz_variants

ns = fuzz_variants.load("base")
World, signed = ns["World"], ns["signed"]
from btc import p2wsh  # noqa: E402
from receipts import BAD_ANSWER, DEFAULT, OPEN, OVERDUE, PAID, PAID_EARLIER  # noqa: E402


def a_pointer_with_no_ride():
    print("Scene 1: the reply to a pointer answer is lost")
    W = World(window=12, reorg_depth=6)
    n, sig, key, s, k = W.live_note(50_000)
    old = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(3)]  # the user's coins, older than what follows
    W.blocks(1)
    before = W.chain.height

    d1 = W.demand(n, sig, k, coin=old[0])
    W.tick()
    payout = W.chain.spender(d1.txid, 0)[0]
    assert W.verdict(d1) == PAID
    print(f"demand 1: {W.verdict(d1)}. The keeper paid the note in {payout.txid[:8]}")

    # The second demand. The node takes the keeper's answer, and the reply never reaches the keeper's software.
    real_submit, lost = W.chain.submit, []
    d2 = W.demand(n, sig, k, coin=old[1])

    def taken_and_no_word_back(tx):
        res = real_submit(tx)
        if not lost and any((i.txid, i.vout) == (d2.txid, 0) for i in tx.vin):
            lost.append(tx)
            raise TimeoutError("no word back from the node")
        return res

    W.chain.submit = taken_and_no_word_back
    W.tick()
    W.chain.submit = real_submit
    a1 = W.chain.spender(d2.txid, 0)[0]
    assert lost and a1.txid == lost[0].txid and W.verdict(d2) == PAID_EARLIER and len(a1.vin) == 2
    print(f"demand 2: {W.verdict(d2)}, by a pointer that rides on the payout's change. The reply was lost. "
          f"The answer left the keeper a coin of {a1.vout[0].value} sats.")
    print("   the keeper's log:", [line for line in W.D.log if "broke" in line or "no word back" in line][-1])
    print(f"   coins the software knows that exist only if the payout does: {[(c[0][:8], c[1]) for c in W.D.rides[payout.txid]]}"
          f"; the answer's own coin {(a1.txid[:8], 0)} is not among them, and not among the keeper's coins: "
          f"{all(c[:2] != (a1.txid, 0) for c in W.D.coins.coins)}")

    # The third demand, while the payout is not buried. Its pointer has nothing to ride on.
    d3 = W.demand(n, sig, k, coin=old[2])
    W.tick()
    a2 = W.chain.spender(d3.txid, 0)[0]
    depth = W.chain.height - W.chain.get_tx(payout.txid)[1]
    assert W.verdict(d3) == PAID_EARLIER and len(a2.vin) == 1 and depth < W.D.reorg_depth
    print(f"demand 3: {W.verdict(d3)}, by a pointer with {len(a2.vin)} input: no ride, and the payout is {depth} blocks deep "
          f"where the keeper is built for reorgs of {W.D.reorg_depth}")

    # The reorg of hole 21. The user sends the third demand again, and the keeper's own answer to it. Nothing else.
    tip = W.chain.height
    assert tip - before <= W.D.reorg_depth
    W.chain.rewind(before)
    assert W.chain.submit(d3).ok and W.chain.submit(a2).ok
    W.chain.mine(tip - W.chain.height + 1)  # the new fork is taller than the old
    W.tick()
    W.blocks(3)
    print(f"after a reorg of {tip - before} blocks: demand 3 reads {W.verdict(d3)!r}; the note is paid ({W.paid_to(n)} sats, "
          f"by a second payment), and the first payment can never come back")
    assert W.verdict(d3) == BAD_ANSWER and W.paid_to(n) == n.amount and W.chain.get_tx(payout.txid) is None
    assert not W.chain.submit(payout).ok
    print("an honest keeper that paid has a bad answer with its own signature on the chain, for good")
    W.close()


def a_second_payment_nobody_recorded():
    print()
    print("Scene 2: the reply to the second payment of a note is lost")
    W = World(window=12)
    n, sig, key, s, k = W.live_note(50_000)
    before = W.chain.height
    d1 = W.demand(n, sig, k)
    W.tick()
    first = W.chain.spender(d1.txid, 0)[0]
    assert W.verdict(d1) == PAID
    tip = W.chain.height
    assert tip - before <= W.D.reorg_depth
    W.chain.rewind(before)  # the demand and the paying answer are gone; the demand is not sent again
    W.chain.mine(tip - before + 1)
    real_submit, lost = W.chain.submit, []

    def taken_and_no_word_back(tx):
        res = real_submit(tx)
        if not lost and res.ok and any(o.spk == n.pay_spk() for o in tx.vout):
            lost.append(tx)
            raise TimeoutError("no word back from the node")
        return res

    W.chain.submit = taken_and_no_word_back
    W.tick()  # the keeper pays the note again, from the same coin; the node takes it; the reply is lost
    W.chain.submit = real_submit
    assert lost and W.paid_to(n) == n.amount and W.chain.get_tx(lost[0].txid) is not None
    print(f"after a reorg of {tip - before} blocks the note is paid again: {W.paid_to(n)} sats are at its address, in "
          f"{lost[0].txid[:8]}. The reply was lost.")
    print("   the keeper's log:", [line for line in W.D.log if "broke" in line][-1])
    print(f"   payouts on the books' record for this note: {sorted(t[:8] for t, _v in W.K.recs[n.hash()].paid_at)} "
          f"(the first, which is gone); note is {W.K.recs[n.hash()].state!r}")
    W.blocks(4)
    d2 = W.demand(n, sig, k)
    W.tick()
    plan = W.K.plan_answer(n.hash(), k, W.chain, d2, buried=W.D.reorg_depth)
    print(f"a demand on the paid note: the books plan {plan}")
    while W.verdict(d2) == OPEN:
        W.blocks(1)
    assert W.verdict(d2) == OVERDUE and W.take_back(n, key, d2) and W.verdict(d2) == DEFAULT
    print(f"after the window: {W.verdict(d2)}. The keeper paid, was awake at every block, and never said so.")
    assert not W.chain.submit(first).ok
    W.close()


if __name__ == "__main__":
    a_pointer_with_no_ride()
    a_second_payment_nobody_recorded()
