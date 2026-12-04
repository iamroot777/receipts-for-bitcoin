"""a01_paper_table.py: the proposal's own flow and its own table of attacks, run on the chain model.

    cd attacks && python3 a01_paper_table.py

This is not an attack. It checks that the build in proposal.py does what docs/TRANSFER.md says, row by
row of "Attacks tried on paper", so that the attacks in the other files are aimed at the right thing.
Each row that holds is a result: it is reported under "what held".
"""
from proposal import (DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, REISSUED, Driver, PDriver, Refused, World, invoice_details,
                      name_invoice, say, sha256, signed, spec_details)
from lightning import FAILED, SUCCEEDED
from receipts import (BAD_ANSWER, DEFAULT, PAID, PAID_EARLIER, SETTLED, answer_with_ref, answer_with_secret, pay_note,
                      spend_payout)
from proof import build_default_proof, verify_default_proof
from btc import p2wsh
from wallet import check_note

HELD = []


def row(fn):
    fn()
    HELD.append(fn.__name__)
    say(f"  held  {fn.__name__}")
    return fn


def refused(fn) -> str:
    try:
        fn()
    except Refused as e:
        return str(e)
    raise AssertionError("expected the keeper to refuse")


def setup(a_amount=80_000, b_amount=50_000):
    """Alice holds a live note. Bob has asked for a deposit note and holds its invoice. Nothing else yet."""
    W = World()
    a, a_sig, a_key, a_s, a_k = W.live_note(a_amount, "alice")
    b, b_sig, b_key, b_s, inv = W.asleep_note(b_amount, "bob")
    return W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv)


@row
def the_five_steps():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    # Bob's wallet checks his note as for any deposit: no `voids`, no `payout`, wakes by the invoice's hash
    assert check_note(b, b_sig, keeper=W.keeper_key.pub, user=b_key.pub, amount=50_000, activate=inv.payment_hash,
                      release=sha256(b_s), min_window=6) == []
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    # Alice's wallet checks her pay note as for any invoice
    assert check_note(p, p_sig, keeper=W.keeper_key.pub, user=a_key.pub, amount=50_000, activate=a.release,
                      release=sha256(p_s), payout=inv.payment_hash, voids=[(a.pay_spk(), a.amount)], min_window=6,
                      my_addresses=[a.pay_spk()], my_hashes=[a.release, p.release, c.release]) == []
    S = lambda n: W.K.recs[n.hash()].state
    assert (S(a), S(p), S(c), S(b)) == (DEAD, LIVE, LIVE, DORMANT)
    assert inv.payment_hash not in W.D.node.invoices, "the keeper's node dropped the invoice"
    k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    assert sha256(k) == b.activate == p.payout and (S(p), S(b)) == (DEAD, LIVE) and W.K.audit() == []
    assert W.D.activation_secret(b.hash()) == k, "an honest keeper tells Bob the secret that woke his note"
    assert not [x for x in W.net.payments if x.payer == "keeper"], "no money moved over Lightning"
    # afterwards: a demand on the pay note is answered with k, a demand on Bob's note is paid
    dp = W.demand(p, p_sig, a_s)
    db = W.demand(b, b_sig, k)
    W.tick()
    assert W.verdict(dp) == SETTLED and W.verdict(db) == PAID and W.K.audit() == []
    W.close()


@row
def alice_pays_her_old_address_and_takes_the_coin_back():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    coin = W.coin(200_000)
    pay = pay_note(a, coin, W.purse, W.purse_script, p2wsh(W.purse_script))
    assert W.chain.submit(pay).ok
    assert W.chain.submit(spend_payout(a, a_key, (pay.txid, 0, a.amount), p2wsh(W.purse_script))).ok
    db = W.demand(b, b_sig, k)
    W.tick()
    assert W.verdict(db) == PAID, "Bob's note names no address of Alice's"
    W.close()


@row
def the_keeper_never_opens_k_and_alice_demands():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    dp = W.demand(p, p_sig, a_s)
    W.tick()
    assert W.verdict(dp) == PAID and W.K.recs[p.hash()].state == ON_CHAIN
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    assert W.K.recs[b.hash()].state == DORMANT and b.activate not in W.K.secrets, "k stays shut"
    W.close()


@row
def not_the_same_amount():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup(a_amount=200_000, b_amount=100_000)
    specs = [{"user": a_key.pub, "amount": 1_000, "release": sha256(b"r1" * 16), "payout": inv.payment_hash}]
    assert "same amount" in refused(lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    assert W.K.recs[a.hash()].state == LIVE and W.K.audit() == []
    W.close()


@row
def k_is_not_opened_while_the_pay_note_is_not_live():
    # asleep
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    specs = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"rp" * 16), "payout": inv.payment_hash}]
    [(p, p_sig)] = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    assert W.K.recs[p.hash()].state == DORMANT
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    W.close()
    # being replaced
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    again = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"rq" * 16)}]
    W.D.reissue(p.hash(), again, signed(a_key, "reissue", p, spec_details(again)))
    assert W.K.recs[p.hash()].state == REISSUED
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    W.close()
    # being withdrawn over Lightning, to a node of Alice's own that holds the payment
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    own = W.net.node("alice's own node", own_software=True)
    hold = own.invoice(p.amount, payment_hash=p.release, final_wait=6)
    W.D.withdraw(p.hash(), hold, signed(a_key, "withdraw", p, invoice_details(hold)))
    assert W.K.recs[p.hash()].state == PAYING
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    own.settle(p_s)
    W.tick()
    assert W.K.recs[p.hash()].state == DEAD
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    assert W.K.recs[b.hash()].state == DORMANT
    W.close()
    # being paid on the chain
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    W.D.withdraw_on_chain(p.hash(), signed(a_key, "withdraw on chain", p, []))
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    assert W.K.recs[b.hash()].state == DORMANT and W.K.audit() == []
    W.close()


@row
def somebody_outside_pays_the_same_invoice():
    # after the pay note was signed: the node no longer has the invoice
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    late = W.net.node("carol").pay(inv)
    W.tick()
    assert late.state == FAILED and "no such invoice" in late.why and W.K.recs[b.hash()].state == DORMANT
    W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    again = W.net.node("carol").pay(inv)
    W.tick()
    assert again.state == FAILED and W.D.node.settled.get(inv.payment_hash) is None
    W.close()
    # before: the pay note is never signed. Asked before the keeper's software has even looked at its node.
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    first = W.net.node("carol").pay(inv)
    assert first.state == SUCCEEDED and W.K.recs[b.hash()].state == DORMANT, "the books have not heard yet"
    specs = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"rp" * 16), "payout": inv.payment_hash}]
    assert "already taken a payment" in refused(
        lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    W.tick()
    assert W.K.recs[b.hash()].state == LIVE and W.K.recs[a.hash()].state == LIVE and W.K.audit() == []
    W.close()


@row
def two_pay_notes_name_one_invoice():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    m, m_sig, m_key, m_s, m_k = W.live_note(50_000, "mallory")
    name_invoice(W, a, a_key, a_s, inv)
    specs = [{"user": m_key.pub, "amount": 50_000, "release": sha256(b"rm" * 16), "payout": inv.payment_hash}]
    assert "K5" in refused(lambda: W.D.reissue(m.hash(), specs, signed(m_key, "reissue", m, spec_details(specs))))
    W.close()
    # and two pay notes in one request, before anybody else has named it
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup(a_amount=100_000)
    both = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"r%d" % i * 16), "payout": inv.payment_hash}
            for i in (1, 2)]
    assert "K5" in refused(lambda: W.D.reissue(a.hash(), both, signed(a_key, "reissue", a, spec_details(both))))
    assert W.K.recs[a.hash()].state == LIVE and W.K.audit() == []
    W.close()


@row
def the_keepers_node_does_not_pay_the_invoice_to_itself_over_lightning():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    # the software as built, which knows nothing of the proposal, is asked to pay it like any invoice
    assert "K4" in refused(lambda: Driver.pay(W.D, p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    assert W.K.recs[p.hash()].state == LIVE and not [x for x in W.net.payments if x.payer == "keeper"]
    W.close()


@row
def bob_opens_his_own_release_secret_before_he_is_paid():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    W.D.tell(b_s)
    assert W.K.recs[b.hash()].state == DEAD
    assert "not asleep" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    dp = W.demand(p, p_sig, a_s)
    W.tick()
    assert W.verdict(dp) == PAID and W.K.audit() == [], "Alice's pay note stays hers"
    W.close()


@row
def alice_demands_her_old_note_where_she_should_open_its_secret():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    specs = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"rp" * 16), "payout": inv.payment_hash},
             {"user": a_key.pub, "amount": 30_000, "release": sha256(b"rc" * 16)}]
    (p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    da = W.demand(a, a_sig, a_k)
    W.tick()
    assert W.verdict(da) == PAID
    W.D.tell(a_s)
    assert W.K.recs[p.hash()].state == DORMANT, "her pay note never wakes"
    assert "not live" in refused(lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv))))
    assert b.activate not in W.K.secrets and W.K.audit() == []
    W.close()


@row
def a_stranger_names_bobs_invoice_and_never_goes_on():
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    m, m_sig, m_key, m_s, m_k = W.live_note(50_000, "stranger")
    name_invoice(W, m, m_key, m_s, inv)
    assert W.net.node("bob's payer").pay(inv).state == FAILED, "Bob's invoice is dead"
    specs = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"rp" * 16), "payout": inv.payment_hash}]
    assert "K5" in refused(lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    W.close()


@row
def rule_k5_is_opened_for_a_payout_and_for_nothing_else():
    """A release hash that is some deposit's `activate` would end its note the moment that deposit is paid for."""
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    as_release = [{"user": a_key.pub, "amount": 50_000, "release": inv.payment_hash}]
    assert "K5" in refused(lambda: W.D.reissue(a.hash(), as_release, signed(a_key, "reissue", a, spec_details(as_release))))
    both = [{"user": a_key.pub, "amount": 50_000, "release": inv.payment_hash, "payout": inv.payment_hash}]
    assert "K5" in refused(lambda: W.D.reissue(a.hash(), both, signed(a_key, "reissue", a, spec_details(both))))
    assert "K5" in refused(lambda: W.D.deposit(W.user("x").pub, 50_000, inv.payment_hash, "a deposit whose release is that hash"))
    # the invoice of a deposit that is already awake, and the invoice of Alice's own live note: refused
    c, c_sig, c_key, c_s, c_k = W.live_note(50_000, "carol")
    for taken in (c.activate, a.activate):
        specs = [{"user": a_key.pub, "amount": 50_000, "release": sha256(b"rx" * 16), "payout": taken}]
        refused(lambda: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs))))
    assert W.K.recs[a.hash()].state == LIVE and W.K.audit() == []
    W.close()


@row
def alice_and_the_keeper_together_cannot_undo_bobs_note():
    """After step 4 the keeper turns on Bob, with everything Alice can give it. The watcher is the judge."""
    W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
    p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
    k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    spk, own = W.D.coins.spk, p2wsh(W.purse_script)
    to_old = pay_note(a, W.coin(200_000), W.purse, W.purse_script, own)  # Alice pays her old address, and takes it back
    to_pay = pay_note(p, W.coin(200_000), W.purse, W.purse_script, own)  # and her pay note's address, the same
    for tx, n in ((to_old, a), (to_pay, p)):
        assert W.chain.submit(tx).ok and W.chain.submit(spend_payout(n, a_key, (tx.txid, 0, n.amount), own)).ok
    tries = [("k itself", lambda m: answer_with_secret(b, W.keeper_key, m, k, spk)),
             ("Alice's old release secret", lambda m: answer_with_secret(b, W.keeper_key, m, a_s, spk)),
             ("the release secret of Alice's pay note", lambda m: answer_with_secret(b, W.keeper_key, m, p_s, spk)),
             ("a pointer at the payment to Alice's old address", lambda m: answer_with_ref(b, W.keeper_key, m, to_old.txid, 0, spk)),
             ("a pointer at the payment to her pay note's address", lambda m: answer_with_ref(b, W.keeper_key, m, to_pay.txid, 0, spk))]
    for what, answer in tries:
        d = W.demand(b, b_sig, k)
        assert W.chain.submit(answer((d.txid, 0, d.vout[0].value))).ok
        assert W.verdict(d) == BAD_ANSWER, what
    d = W.demand(b, b_sig, k)
    W.tick()
    assert W.verdict(d) == PAID, "and the honest keeper's software pays him"
    W.close()


@row
def a_keeper_that_goes_silent_is_in_default_and_the_proof_file_checks():
    """Nothing changes in the judge or the proof: both notes are ordinary notes. Shown for each of the two."""
    for silent_towards in ("bob, after it opened k", "alice, after it took her old secret"):
        W, (a, a_sig, a_key, a_s, a_k), (b, b_sig, b_key, b_s, inv) = setup()
        p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
        if silent_towards.startswith("bob"):
            k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
            n, sig, key, tag = b, b_sig, b_key, k
        else:
            n, sig, key, tag = p, p_sig, a_key, a_s
        d = W.demand(n, sig, tag)  # from here on the keeper does nothing: no tick
        W.chain.mine(n.window - 1)
        assert W.take_back(n, key, d) and W.verdict(d) == DEFAULT, silent_towards
        good, why = verify_default_proof(build_default_proof(W.chain, n, sig, d.txid), W.chain.merkle_root,
                                         keeper=W.keeper_key.pub)
        assert good and why.startswith(DEFAULT), (silent_towards, why)
        W.close()


@row
def an_inside_payment_while_a_demand_on_the_pay_note_waits():
    """Not in the table. Rule D5's second half says: no payment starts for a note while a demand on it waits.

    The keeper has no coin to pay with, so a demand on the pay note waits. With the rule the inside payment
    is refused and the demand waits on. Without it the keeper opens k and answers the demand with k. Either
    way nothing is paid twice.
    """
    for waits in (True, False):
        software = PDriver if waits else type("DoesNotWait", (PDriver,), {"wait_for_demands": False})
        W = World(software=software)
        a, a_sig, a_key, a_s, a_k = W.live_note(80_000, "alice")
        b, b_sig, b_key, b_s, inv = W.asleep_note(50_000, "bob")
        p, p_sig, p_s, c, c_sig = name_invoice(W, a, a_key, a_s, inv)
        spare, W.D.coins.coins = W.D.coins.coins, []
        dp = W.demand(p, p_sig, a_s)
        W.tick()
        assert W.verdict(dp) == "OPEN" and W.K.recs[p.hash()].state == LIVE
        ask = lambda: W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
        if waits:
            assert "D5" in refused(ask)
            W.D.coins.coins = spare
            W.blocks(1)
            assert W.verdict(dp) == PAID and W.K.recs[b.hash()].state == DORMANT
            assert "not live" in refused(ask)
        else:
            k = ask()
            W.tick()
            assert W.verdict(dp) == SETTLED and W.K.recs[b.hash()].state == LIVE, "answered with k, from the marker alone"
            W.D.coins.coins = spare
            db = W.demand(b, b_sig, k)
            W.tick()
            assert W.verdict(db) == PAID and W.paid_to(p) == 0
        assert W.K.audit() == [] and not any("broke" in line for line in W.D.log)
        W.close()


if __name__ == "__main__":
    say(f"\n{len(HELD)} rows hold on the chain model, with the build in proposal.py: the proposal's own flow and "
        f"table, rule K5, two checks with the watcher and the proof file, and one question the text leaves open")
