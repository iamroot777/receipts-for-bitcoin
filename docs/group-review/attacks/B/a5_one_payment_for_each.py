"""The marker does not pay. One group, and the keeper has to make a payment of its own for every note in it.

The page: "In a group each further person adds what one more payment and one more piece of evidence cost the keeper, about 80 vbytes' worth." That is
43 vbytes for an output and 33 for a pointer. It holds if one transaction pays them all. The holder of the notes decides whether it does.

  1. The attacker holds N small notes, and asks for each to be paid over Lightning, to a node of its own. That node holds the payments.
  2. It posts one demand for all N.
  3. At each block its node refuses one payment. That note is owed, its demand is running, and the keeper's software pays it in the next block. One
     note a block, each with a transaction of its own: 165 vbytes, and 33 more in the answer to point at it.

The keeper is honest, looks at every block and holds plenty. The fees are exactly those the notes were signed for (600 sats for a plain payment, a marker
of 1,500 alone and 300 for each further entry).
"""
from group_keeper import *
from driver_tests import invoice_details


def run(people, window, how, together=False, amount=1_000):
    W = GroupWorld(window=window, coins=8)
    W.D.pay_late_ones_together = together
    notes = [W.live_note(amount) for _ in range(people)]
    coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in notes] if how.startswith("alone") else []
    W.blocks(4)
    own = W.net.node("the attacker's node", own_software=True)
    if how != "nothing in flight":
        for n, sig, key, s, k in notes:
            inv = own.invoice(n.amount, payment_hash=n.release, final_wait=W.D.longest_wait)
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
    start = W.chain.height + 1
    if how.startswith("alone"):
        spk = p2wsh(W.purse_script)  # for the comparison: each with a marker of its own, all in one block
        demands = [build_demand(n, k, coin, W.purse, W.purse_script, spk) for (n, sig, key, s, k), coin in zip(notes, coins)]
        with W.chain.block():
            assert all(W.chain.submit(d).ok for d in demands)
        W.bulletin.update({d.txid: (n, sig) for d, (n, sig, *_r) in zip(demands, notes)})
        markers = sum(d.vout[0].value for d in demands)
        paid_by_attacker = sum(d.vsize for d in demands) * RATE
    else:
        g, d = W.group(notes)
        demands, markers, paid_by_attacker = [d], g.marker, d.vsize * RATE
    W.tick()
    if how != "nothing in flight":
        for n, *_ in notes:
            own.cancel(n.release)
            W.tick()  # the keeper hears of it, and its payment is in the next block
    W.blocks(12)
    fees, count = W.fees_of_payments(start)
    if how.startswith("alone"):
        answers = [W.chain.spender(d.txid, 0)[0] for d in demands]
        answer_fees = sum(d.vout[0].value - a.vout[0].value for d, a in zip(demands, answers))
        good = all(W.verdict(d) in GOOD for d in demands)
        size = sum(a.vsize for a in answers)
    else:
        a, _i, when = W.chain.spender(demands[0].txid, 0)
        answer_fees, size = g.marker - a.vout[0].value, a.vsize
        good = all(v in GOOD for v in W.verdicts(notes, demands[0])) and when + 3 < W.chain.get_tx(demands[0].txid)[1] + window
    assert good and W.K.audit() == []
    W.close()
    net = markers - fees - answer_fees
    print(f"  {people:3} notes of {amount:,}, window {window}, {how + (', late ones paid together' if together else ''):45}: "
          f"{count:3} payments, {fees:6,} sats; answers {size:6,} vbytes, {answer_fees:6,}; markers {markers:7,}. The keeper: {net:+8,}. "
          f"The attacker: {-(markers + round(paid_by_attacker)):+8,}")
    return net


print("what the keeper is left with after one group, at the fees the notes were signed for:")
for people, window in ((10, 30), (50, 80), (100, 144), (250, 288)):
    calm = run(people, window, "nothing in flight")
    hurt = run(people, window, "each refused a block after the last")
    fixed = run(people, window, "each refused a block after the last", together=True)
    assert calm > 0 > hurt and fixed > 0
print("the same notes, each demanded alone, for comparison:")
assert run(100, 144, "alone, each refused a block after the last") > 0
