"""a03_kill_a_deposit.py: anybody with a note can kill anybody's deposit invoice, by its hash, for nothing.

    cd attacks && python3 a03_kill_a_deposit.py

TRANSFER.md lists this attack: "A stranger who has seen Bob's invoice names it in a pay note of its own
and never goes on. Bob's invoice is dead. He asks for another. Not closed." Three things it does not say:

  1. It costs the stranger nothing and needs no live note. The proposal's rule for the software drops the
     invoice BEFORE the books hear of the request. A request the books then refuse has already killed it.
     A note of the stranger's own that was never paid for is enough to pass rule D6.
  2. It is not only Bob's invoice. Every deposit (SPEC 6.1) and every payment received from outside (6.7)
     goes through an invoice of the keeper's own. To name one the stranger needs its payment hash and its
     amount and nothing else. Argued, not run: every node a Lightning payment passes through sees both.
  3. It can be done again every time the user asks for a new invoice.

Nobody loses money. A user of the keeper can be kept from ever depositing. Before the proposal no request
of one user could touch another user's deposit note: that is what rule D6 was made for (SPEC 12.16).

Part 4 tries one way to close it: naming an invoice is a request about the deposit note behind it too, so
it carries a signature by the key THAT note names.
"""
from proposal import (DORMANT, LIVE, PDriver, Refused, World, invoice_details, name_invoice, request_message, say,
                      sha256, signed, spec_details)
from lightning import FAILED, SUCCEEDED


def refused(fn) -> str:
    try:
        fn()
    except Refused as e:
        return str(e)
    raise AssertionError("expected the keeper to refuse")


def part_1_for_nothing():
    say("Part 1. A stranger with no money at the keeper kills Bob's invoice.")
    W = World()
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")  # Bob asks for a deposit note and gets its invoice
    s, s_sig, s_key, s_s, _s_inv = W.asleep_note(1_000, "stranger")  # so does the stranger, and never pays for it
    specs = [{"user": s_key.pub, "amount": 50_000, "release": sha256(b"sr" * 16), "payout": inv.payment_hash}]
    why = refused(lambda: W.D.reissue(s.hash(), specs, signed(s_key, "reissue", s, spec_details(specs))))
    say(f"  1. The stranger asks to have its own unpaid note turned into a pay note for Bob's invoice.")
    say(f"     The books refuse: {why}")
    assert "K1" in why and W.K.namers(inv.payment_hash) == [] and W.K.recs[b.hash()].state == DORMANT
    paid = W.net.node("bob's wallet").pay(inv)  # Bob pays his deposit, as SPEC 6.1 says
    W.tick()
    assert paid.state == FAILED and "no such invoice" in paid.why and W.K.recs[b.hash()].state == DORMANT
    say(f"  2. Bob pays his invoice. The payment fails: {paid.why}. No note names his invoice. Nothing tells him why.")
    assert sum(W.D.node.settled.values()) == 0 and W.K.audit() == []
    W.close()


def part_2_an_ordinary_deposit_by_its_hash():
    say()
    say("Part 2. A request the books accept kills it too, whatever the order: a live note of the same amount will do.")
    say("  The stranger knows the payment hash and the amount of Dave's deposit, and nothing else of the invoice.")
    say("  (Run: the stranger acts first, Dave pays after. Argued, not run: on Lightning a node on the route sees")
    say("  both when the payment reaches it, and can hold the payment while it does this. The stand-in has no")
    say("  payment on its way.)")
    W = World()
    r, r_sig, r_key, r_s, r_k = W.live_note(50_000, "routing-node")  # the stranger's own money at the keeper
    d, d_sig, d_key, d_s, inv = W.asleep_note(50_000, "dave")  # Dave's deposit: he never showed the invoice to anyone
    seen_hash, seen_amount = inv.payment_hash, inv.amount  # all that a node on the route sees
    specs = [{"user": r_key.pub, "amount": seen_amount, "release": sha256(b"rr" * 16), "payout": seen_hash}]
    [(p, p_sig)] = W.D.reissue(r.hash(), specs, signed(r_key, "reissue", r, spec_details(specs)))
    W.D.tell(r_s)
    arrives = W.net.node("dave's wallet").pay(inv)
    W.tick()
    assert arrives.state == FAILED and W.K.recs[d.hash()].state == DORMANT
    say(f"  1. It names the hash in a pay note of its own. Dave's payment arrives and fails: {arrives.why}.")
    again = [{"user": r_key.pub, "amount": 50_000, "release": sha256(b"r2" * 16)}]
    [(fresh, _)] = W.D.reissue(p.hash(), again, signed(r_key, "reissue", p, spec_details(again)))
    W.D.tell(b"rr" * 16)
    assert W.K.recs[fresh.hash()].state == LIVE and W.K.audit() == []
    say("  2. It never has the invoice paid. It turns its pay note into a plain note again. It has lost nothing.")
    W.close()


def part_3_every_time():
    say()
    say("Part 3. Every new invoice Bob asks for is killed the same way.")
    W = World()
    s, s_sig, s_key, s_s, _ = W.asleep_note(1_000, "stranger")
    killed = 0
    for attempt in range(5):
        b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
        specs = [{"user": s_key.pub, "amount": 50_000, "release": sha256(b"s%d" % attempt * 16), "payout": inv.payment_hash}]
        refused(lambda: W.D.reissue(s.hash(), specs, signed(s_key, "reissue", s, spec_details(specs))))
        killed += W.net.node("bob's wallet").pay(inv).state == FAILED
    W.tick()
    assert killed == 5 and sum(W.D.node.settled.values()) == 0
    say(f"  {killed} of 5 invoices killed. The stranger still holds one note that was never paid for, and nothing else.")
    W.close()


class AskTheOwner(PDriver):
    """One way to close it. Naming an invoice is a request about the deposit note behind it as well (rule D6)."""

    def reissue(self, note_hash, specs, sig, consents=None):
        self._asked_by_owner("reissue", note_hash, spec_details, specs, sig)
        for s in specs:
            d = self.K.own_deposit(s.get("payout")) if isinstance(s.get("payout"), bytes) else None
            if d is not None:  # the deposit note's own key must have asked for this invoice to be paid from inside
                self._asked_by_owner("pay me from inside", d, lambda x: x, [], (consents or {}).get(d))
        return super().reissue(note_hash, specs, sig)


def part_4_one_way_to_close_it():
    say()
    say("Part 4. If naming an invoice needs a signature by the key of the deposit note behind it:")
    W = World(software=AskTheOwner)
    a, a_sig, a_key, a_s, a_k = W.live_note(50_000, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
    s, s_sig, s_key, s_s, _ = W.asleep_note(1_000, "stranger")
    specs = [{"user": s_key.pub, "amount": 50_000, "release": sha256(b"sr" * 16), "payout": inv.payment_hash}]
    why = refused(lambda: W.D.reissue(s.hash(), specs, signed(s_key, "reissue", s, spec_details(specs))))
    assert "D6" in why and inv.payment_hash in W.D.node.invoices, "refused before the node was told anything"
    say(f"  the stranger is refused before the node is told to drop anything: {why}")
    token = b_key.sign_msg(request_message("pay me from inside", b.hash(), []))  # Bob hands this to Alice with the invoice
    specs = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"ar" * 16), "payout": inv.payment_hash}]
    [(p, p_sig)] = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)), consents={b.hash(): token})
    W.D.tell(a_s)
    k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    assert W.K.recs[b.hash()].state == LIVE and sha256(k) == b.activate and W.K.audit() == []
    say("  Alice, who got the signature from Bob with the invoice, pays him as before.")
    W.close()


if __name__ == "__main__":
    part_1_for_nothing()
    part_2_an_ordinary_deposit_by_its_hash()
    part_3_every_time()
    part_4_one_way_to_close_it()
