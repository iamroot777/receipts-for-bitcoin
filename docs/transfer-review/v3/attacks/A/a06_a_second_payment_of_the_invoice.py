"""a06_a_second_payment_of_the_invoice.py: a keeper that cheats keeps Alice's value, and no default follows.

    cd attacks && python3 a06_a_second_payment_of_the_invoice.py

TRANSFER.md, what must be true, 4: "A keeper that cheats Alice or Bob ends in a default, like any other."

The secret that ends Alice's pay note is the keeper's own. The keeper's node opens it whenever ANYBODY pays
that invoice over Lightning. And the invoice is Bob's deposit invoice: Bob may pay it himself, his wallet's
rule U10 says that paying it buys his note, and that is the ordinary way to make a deposit (SPEC 6.1).
When he does, his note is awake by his own money, Alice's pay note reads SETTLED, and the keeper has been
paid twice for one note. This is the kind of hole 9 (a secret that opens for another reason than the
payment the wallet asked for) and of SPEC 12.19 (a keeper that holds the secret of an invoice somebody
else paid). There it takes luck. Here the keeper is the payee, so it takes one payment by anybody.

One thing stands in the way: the proposal's rule for the software, "the node is told to drop that invoice".
It binds an honest keeper. No wallet and no watcher can see whether a keeper kept it.

Part 1. A keeper that cheats: it signs Alice's pay note, leaves the invoice payable, and stalls. Bob, who
  has seen no money, pays his own deposit invoice. (Or Alice pays it from another wallet. Or anyone Bob
  gave it to.) Alice's value stays with the keeper. No default follows, and the proof file has nothing.
Part 2. An honest keeper whose node cannot look and drop in one step, with a payment in between. This
  does NOT show that a real node has such a gap: lightning.py has no call to drop an invoice at all, and a
  payment there arrives in the instant it is sent. The gap is assumed. What follows from it is run.
Part 3. The proposal as written, with a node that looks and drops in one step: the second payment fails.

In parts 1 and 2 the books are as the proposal's text leaves them: told that a deposit was collected,
they take the keeper's word, as keeper.py does today. The keeper's money check and its audit see nothing
in either part, because the keeper is not short. It is over.
"""
from proposal import (DEAD, DORMANT, LIVE, Keeper, PDriver, PKeeper, Refused, World, invoice_details, name_invoice, say,
                      sha256, signed, spec_details)
from lightning import FAILED, SUCCEEDED
from receipts import PAID, SETTLED
from wallet import promise_or_gift
from proof import build_default_proof, verify_default_proof


class TextOnly(PKeeper):
    """The books as the proposal's text leaves them: told that a deposit was collected, they take the keeper's word."""
    deposit_collected = Keeper.deposit_collected


class DoesNotDrop(PDriver):
    """A keeper's software that leaves the invoice payable."""
    drop_first = False


class TwoCalls(PDriver):
    """A keeper's node that is asked first, and told to drop second. `between` is whatever happens in the gap."""
    between = None

    def reissue(self, note_hash, specs, sig):
        self._asked_by_owner("reissue", note_hash, spec_details, specs, sig)
        for s in specs:
            p = s.get("payout")
            if self._own_invoice(p):
                if p in self.node.settled or self.node.held(p):  # first call: look
                    raise Refused("the keeper's node has already taken a payment for that invoice")
                if self.between:
                    self.between()
                self.node.invoices.pop(p, None)  # second call: drop, and nobody looks again
                self.node.known.pop(p, None)
        return self.K.reissue(note_hash, specs)


def what_follows(W, a_key, a_s, p, p_sig, b, b_sig, c, c_sig, inv, k):
    """From the moment somebody else's payment of the invoice has been taken. The same in parts 1 and 2."""
    W.tick()
    S = lambda n: W.K.recs[n.hash()].state
    assert (S(p), S(b), S(c)) == (DEAD, LIVE, LIVE)
    say(f"   The keeper's software sees its node was paid and tells the books. They open k.")
    say(f"   Alice's pay note is {S(p)}. Bob's note is {S(b)}.")
    try:
        W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
        raise AssertionError("paid twice")
    except Refused as why:
        say(f"   Alice asks to have the invoice paid from her pay note. Refused: {why}")
    d = W.demand(p, p_sig, a_s)
    W.tick()
    assert W.verdict(d) == SETTLED and W.paid_to(p) == 0
    say(f"   Alice demands her pay note. The keeper shows k. Verdict: {W.verdict(d)}. She is paid nothing for it.")
    good, why = verify_default_proof(build_default_proof(W.chain, p, p_sig, d.txid), W.chain.merkle_root)
    assert not good and SETTLED in why
    say(f"   As a default proof her demand fails: {why}")
    db, dc = W.demand(b, b_sig, k), W.demand(c, c_sig, a_s)
    W.tick()
    assert W.verdict(db) == PAID and W.verdict(dc) == PAID
    came_in, went_out = sum(W.D.node.settled.values()), W.paid_to(b) + W.paid_to(c) + W.paid_to(p)
    say(f"   Everything else is demanded and paid. Came in over Lightning: {came_in} sats. Went out: {went_out}.")
    say(f"   The keeper holds {came_in - went_out} sats that nobody can claim. Audit: {W.K.audit() or 'nothing wrong'}. "
        f"Defaults: none.")
    assert came_in - went_out == p.amount and W.K.audit() == [] and not any("broke" in x for x in W.D.log)


def part_1_a_keeper_that_cheats():
    say("Part 1. A keeper that leaves the invoice payable, and stalls.")
    W = World(books=TextOnly, software=DoesNotDrop)
    a, a_sig, a_key, a_s, a_k = W.live_note(80_000, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)  # steps 1 to 3 of the proposal
    assert W.K.recs[p.hash()].state == LIVE and inv.payment_hash in W.D.node.invoices
    say("1. Alice has her pay note for Bob's invoice and has opened her old secret. The keeper does not open k.")
    gift = promise_or_gift(b, b_sig, invoice_hash=inv.payment_hash, invoice_amount=inv.amount, invoice_text=inv.description,
                           keeper=W.keeper_key.pub, user=b_key.pub, release=sha256(b_s), min_window=6)
    assert gift == [], "rule U10: paying this invoice buys Bob his own note"
    paid = W.net.node("bob's wallet").pay(inv)  # Bob pays his own deposit invoice, as SPEC 6.1 says
    assert paid.state == SUCCEEDED and sha256(paid.secret) == b.activate
    say("2. Bob has seen no money. He pays his own deposit invoice. His wallet's rule U10 says it buys his note.")
    say("   The keeper's node takes his payment.")
    what_follows(W, a_key, a_s, p, p_sig, b, b_sig, c, c_sig, inv, paid.secret)
    say(f"   Bob paid {paid.amount} sats and holds a note for {b.amount}. Alice's {p.amount} sats reached nobody.")
    W.close()


def part_2_an_honest_keeper_and_a_gap():
    say()
    say("Part 2. An honest keeper, and a node that looks first and drops second, with a payment in between (assumed).")
    W = World(books=TextOnly, software=TwoCalls)
    a, a_sig, a_key, a_s, a_k = W.live_note(80_000, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
    slipped = []
    W.D.between = lambda: slipped.append(W.net.node("carol").pay(inv))
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    assert slipped[0].state == SUCCEEDED
    say("1. Alice asks for a pay note. The node says the invoice is unpaid. Carol's payment arrives and is taken.")
    say("   The node is told to drop the invoice. The books sign. Alice checks her notes and opens her old secret.")
    what_follows(W, a_key, a_s, p, p_sig, b, b_sig, c, c_sig, inv, slipped[0].secret)
    W.close()


def part_3_the_proposal_as_written():
    say()
    say("Part 3. The proposal as written, and a node that looks and drops in one step.")
    W = World()
    a, a_sig, a_key, a_s, a_k = W.live_note(80_000, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    paid = W.net.node("bob's wallet").pay(inv)
    W.tick()
    assert paid.state == FAILED and W.K.recs[p.hash()].state == LIVE and W.K.recs[b.hash()].state == DORMANT
    say(f"   Bob's payment of his own invoice fails: {paid.why}. Alice's pay note is still hers. Held.")
    W.close()


if __name__ == "__main__":
    part_1_a_keeper_that_cheats()
    part_2_an_honest_keeper_and_a_gap()
    part_3_the_proposal_as_written()
