"""collect_after_pay_note.py: the books' other door for k. Hole 15 again, in a new shape.

The proposal checks its conditions "when the secret is opened". The books open a deposit's secret in a
second place: deposit_collected(D), which the software calls when its node says the deposit's invoice
was paid (rule D1). It wakes D and, through learn(), ends every note whose payout is D's `activate`:
Alice's pay note. It does so in whatever state the pay note is in.

The software is meant never to make that call once a pay note names the invoice (it dropped the
invoice at the node). But the books are meant to refuse what they can tell is wrong, even from the
keeper's own software (SPEC section 10; hole 15). Here the books can tell: they hold a pay note that
names D's invoice. For each state of the pay note, this script makes the call and asks:
do the books refuse, does Keeper.audit notice, and what does the keeper then owe?

In the first run nobody paid the invoice from outside: the call is a mistake of the software. The
keeper received Alice's 50,000 and nothing else.
"""
from proposal import (DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Refused, World, invoice_details, sha256,
                      signed, spec_details, transfer_setup)


def owed_after(W, t, state):
    """Drive the case to its end the way the users would. Returns what the keeper paid out, plus Alice's
    change note where it is still owed (30,000: she opened her old secret, so it is awake and nothing ended it)."""
    a, p, c, d = t["a_note"], t["p_note"], t["c_note"], t["d_note"]
    paid = 0 if state == DORMANT else c.amount
    assert state == DORMANT or W.K.recs[c.hash()].state == LIVE
    k = W.D.activation_secret(d.hash())  # anybody may ask the keeper for the secret that woke a note
    assert k is not None and sha256(k) == d.activate, "the books now say Bob's note is awake"
    bd = W.demand(d, t["d_sig"], k)  # Bob demands his note
    W.tick()
    paid += W.paid_to(d)
    if state == DORMANT:
        # Alice had not yet opened her old note's secret. Her old note is still owed by the books: she demands it.
        ad = W.demand(a, t["a_sig"], t["a_k"])
        W.tick()
        paid += W.paid_to(a)
        return paid, {"bob": W.verdict(bd), "alice's old note": W.verdict(ad)}
    if state == PAYING:
        # Alice's own wallet takes the withdrawal of her pay note it was holding.
        W.net.node("alice-hold", own_software=True).settle(t["p_rel"])
        W.tick()
        paid += W.net.node("alice-hold").settled.get(p.release, 0)
        return paid, {"bob": W.verdict(bd)}
    if state == ON_CHAIN:
        paid += W.paid_to(p)
        return paid, {"bob": W.verdict(bd)}
    if state == REISSUED:
        W.D.tell(t["p_rel"])  # Alice opens the pay note's secret to wake its replacement, and demands it
        rd = W.demand(t["p2_note"], t["p2_sig"], t["p_rel"])
        W.tick()
        paid += W.paid_to(t["p2_note"])
        return paid, {"bob": W.verdict(bd), "alice's replacement": W.verdict(rd)}
    return paid, {"bob": W.verdict(bd)}


def case(state):
    W = World(tag="c" + state[:3])
    t = transfer_setup(W)
    p, d = t["p_note"], t["d_note"]
    if state != DORMANT:
        W.D.tell(t["a_rel"])  # Alice opens her old secret: the pay note wakes, and so does her change
    if state == PAYING:
        hold = W.net.node("alice-hold", own_software=True)
        inv = hold.invoice(p.amount, payment_hash=p.release, final_wait=6)
        W.D.withdraw(p.hash(), inv, signed(t["a_key"], "withdraw", p, invoice_details(inv)))
    elif state == ON_CHAIN:
        W.D.withdraw_on_chain(p.hash(), signed(t["a_key"], "withdraw on chain", p, []))
    elif state == REISSUED:
        specs = [{"user": t["a_key"].pub, "amount": p.amount, "release": sha256(b"alice p2 release"), "label": "p2"}]
        [(t["p2_note"], t["p2_sig"])] = W.D.reissue(p.hash(), specs, signed(t["a_key"], "reissue", p, spec_details(specs)))
    assert W.K.recs[p.hash()].state == state, (W.K.recs[p.hash()].state, state)
    assert W.K.audit() == []
    # Would the proposal's own door refuse? It must, in every state but LIVE.
    try:
        W.K.open_transfer(p.hash())
        refused_by_transfer_rule = False
    except Refused:
        refused_by_transfer_rule = True
    # The other door.
    try:
        W.K.deposit_collected(d.hash())
        refused = False
    except Refused:
        refused = True
    audit = W.K.audit()
    after = (W.K.recs[p.hash()].state, W.K.recs[d.hash()].state)
    paid, verdicts = owed_after(W, t, state)
    print(f"pay note {state:>15}: transfer rule refuses: {refused_by_transfer_rule!s:5}  deposit_collected refused: "
          f"{refused!s:5}  then pay note/Bob's note = {after[0]}/{after[1]}  audit: {audit or '[]'}  "
          f"keeper took in 50000 and pays out {paid}  {verdicts}")
    W.close()
    return paid


if __name__ == "__main__":
    total = {s: case(s) for s in (DORMANT, PAYING, ON_CHAIN, REISSUED, LIVE)}
    over = {s: v - 50_000 for s, v in total.items() if v > 50_000}
    print("paid out beyond the 50,000 taken in:", over)
