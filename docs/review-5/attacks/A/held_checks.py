"""held_checks.py: attacks that were tried on the chain model and did not work. Each prints what happened.

The World is the project's own, from driver_tests.py (copied, not changed).

    cd DIR/attacks && python3 held_checks.py
"""
import fuzz_variants

ns = fuzz_variants.load("base")
World, signed = ns["World"], ns["signed"]
from btc import Tx, TxIn, TxOut, p2wsh, sha256, sign_input  # noqa: E402
from driver import consent_message, invoice_details, spec_details  # noqa: E402
from keeper import DEAD, DORMANT, LIVE, ON_CHAIN, PAYING, Refused  # noqa: E402
from lightning import FAILED, SUCCEEDED, Invoice  # noqa: E402
from receipts import FEE, PAID, PAID_EARLIER, SETTLED, marker_script, tag_output  # noqa: E402

HELD = []


def held(what):
    HELD.append(what)
    print("  held:", what)


def keeper_paid(W):
    """Sats the keeper sent over Lightning, and sats on the chain at any note's address from a coin of the keeper's."""
    ln = sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == SUCCEEDED)
    spks = {r.note.pay_spk() for r in W.K.recs.values()}
    chain = 0
    for _h, block in W.chain.blocks_from(0):
        for tx in block:
            if any((got := W.chain.get_tx(i.txid)) is not None and got[0].vout[i.vout].spk == W.D.coins.spk for i in tx.vin):
                chain += sum(o.value for o in tx.vout if o.spk in spks)
    return ln, chain


def pay_note_for(W, n, key, s, payee, amount, tag):
    """Turn note n into one note that is to pay an invoice of `payee`, held by the payee. Returns the pay note and the rest."""
    secret = sha256(b"payee secret " + tag)
    release = sha256(b"pay note release " + tag)
    inv = payee.invoice(amount, payment_hash=sha256(secret), final_wait=6)
    specs = [{"user": key.pub, "amount": amount, "release": sha256(release), "payout": inv.payment_hash}]
    [(p, p_sig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
    W.D.tell(s)
    return p, p_sig, inv, secret, release


def secret_told_while_its_payment_is_in_flight():
    W = World()
    n, sig, key, s, k = W.live_note(50_000)
    payee = W.net.node("payee", own_software=True)
    p, p_sig, inv, secret, release = pay_note_for(W, n, key, s, payee, 50_000, b"1")
    W.D.pay(p.hash(), inv, signed(key, "pay", p, invoice_details(inv)))
    assert W.K.recs[p.hash()].state == PAYING
    W.D.tell(release)  # the user opens the pay note's own release secret while the payment hangs
    assert W.K.recs[p.hash()].state == DEAD
    for ask in (lambda: W.D.withdraw_on_chain(p.hash(), signed(key, "withdraw on chain", p, [])),
                lambda: W.D.reissue(p.hash(), [{"user": key.pub, "amount": 50_000, "release": sha256(b"x" * 32)}],
                                    signed(key, "reissue", p, [[key.pub.hex(), 50_000, sha256(b"x" * 32).hex(), None, ""]]))):
        try:
            ask()
            raise AssertionError("a dead note was acted on")
        except Refused:
            pass
    payee.settle(secret)
    W.tick()
    d = W.demand(p, p_sig, s)
    W.blocks(1)
    ln, chain = keeper_paid(W)
    assert (ln, chain) == (50_000, 0) and W.verdict(d) == SETTLED and W.K.audit() == []
    W.close()
    held("open a pay note's release secret while its Lightning payment hangs, then have the payee take it: paid once "
         f"({ln} sats), demand reads SETTLED")


def payout_secret_told_for_a_note_turned_into_new_ones():
    W = World()
    n, sig, key, s, k = W.live_note(50_000)
    payee = W.net.node("payee", own_software=True)
    p, p_sig, inv, secret, release = pay_note_for(W, n, key, s, payee, 50_000, b"2")
    specs = [{"user": key.pub, "amount": 50_000, "release": sha256(b"c" * 32)}]
    [(c, c_sig)] = W.D.reissue(p.hash(), specs, signed(key, "reissue", p, spec_details(specs)))
    W.D.tell(secret)  # the payee's secret reaches the keeper, and the keeper paid nothing for it
    assert W.K.recs[p.hash()].state == DEAD and W.K.recs[c.hash()].state == DORMANT
    W.D.tell(release)
    assert W.K.recs[c.hash()].state == LIVE
    d_old, d_new = W.demand(p, p_sig, s), W.demand(c, c_sig, release)
    W.blocks(1)
    ln, chain = keeper_paid(W)
    assert (W.verdict(d_old), W.verdict(d_new)) == (SETTLED, PAID) and (ln, chain) == (0, 50_000) and W.K.audit() == []
    W.close()
    held("show the keeper the invoice's secret for a pay note already turned into new notes, then open its release "
         "secret: the old note reads SETTLED, the new one is paid once")


def a_demand_that_pays_its_own_note():
    W = World(window=12)
    n, sig, key, s, k = W.live_note(50_000)
    coin = W.chain.faucet(p2wsh(W.purse_script), 200_000)
    tx = Tx(vin=[TxIn(coin[0], coin[1])],
            vout=[TxOut(n.marker_min, p2wsh(marker_script(n))), tag_output(k), TxOut(n.amount, n.pay_spk()),
                  TxOut(coin[2] - n.marker_min - n.amount - FEE, p2wsh(W.purse_script))])
    tx.vin[0].witness = [sign_input(W.purse, tx, 0, W.purse_script, coin[2]), W.purse_script]
    assert W.chain.submit(tx).ok
    W.bulletin[tx.txid] = (n, sig)
    W.tick()
    first = W.verdict(tx)
    W.blocks(4)
    again = W.demand(n, sig, k)
    W.tick()
    ln, chain = keeper_paid(W)
    assert first == PAID and W.verdict(again) == PAID_EARLIER and (ln, chain) == (0, 50_000) and W.K.audit() == []
    W.close()
    held("a demand whose own transaction pays the note's address at output 2: the keeper pays the note itself, once; "
         "verdicts PAID, then PAID EARLIER")


def inside_payment_after_the_pay_note_was_paid_on_the_chain():
    W = World()
    a, a_sig, a_key, a_s, a_k = W.live_note(100_000)
    bob, b_s = W.user("bob"), sha256(b"bob's release secret")
    b, b_sig, inv = W.D.deposit(bob.pub, 60_000, sha256(b_s), "bob's note")
    specs = [{"user": a_key.pub, "amount": 60_000, "release": sha256(b"p" * 32), "payout": inv.payment_hash,
              "consent": bob.sign_msg(consent_message(b.hash()))},
             {"user": a_key.pub, "amount": 40_000, "release": sha256(b"c" * 32)}]
    (p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    W.D.tell(a_s)
    d = W.demand(p, p_sig, a_s)  # Alice demands her pay note before she asks for the payment
    W.tick()
    assert W.verdict(d) == PAID and W.K.recs[p.hash()].state == ON_CHAIN
    try:
        W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
        raise AssertionError("the keeper opened its secret for a note it had paid on the chain")
    except Refused:
        pass
    assert W.K.recs[b.hash()].state == DORMANT and W.D.activation_secret(b.hash()) is None
    assert W.net.node("outside").pay(inv).state == FAILED
    # the same, with the reorg that takes the demand and the answer away: the note is paid again, the secret stays shut
    before = W.chain.get_tx(d.txid)[1] - 2
    tip = W.chain.height
    W.chain.rewind(before)
    W.chain.mine(tip - before + 1)
    W.tick()
    try:
        W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
        raise AssertionError("the keeper opened its secret after a reorg")
    except Refused:
        pass
    ln, chain = keeper_paid(W)
    assert W.paid_to(p) == p.amount and (ln, chain) == (0, 60_000) and W.K.recs[b.hash()].state == DORMANT and W.K.audit() == []
    W.close()
    held("demand a pay note that names the keeper's own invoice, be paid on the chain, then ask for the payment inside "
         "(also after a reorg took the demand and the answer away): refused, the payee's note stays asleep, paid once")


def inside_payment_after_alice_paid_her_own_pay_note():
    W = World()
    a, a_sig, a_key, a_s, a_k = W.live_note(100_000)
    bob, b_s = W.user("bob"), sha256(b"bob's release secret")
    b, b_sig, inv = W.D.deposit(bob.pub, 100_000, sha256(b_s), "bob's note")
    specs = [{"user": a_key.pub, "amount": 100_000, "release": sha256(b"p" * 32), "payout": inv.payment_hash,
              "consent": bob.sign_msg(consent_message(b.hash()))}]
    [(p, p_sig)] = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    W.D.tell(a_s)
    W.chain.faucet(p.pay_spk(), p.amount)  # Alice pays her own pay note's address, and the old note's as well
    W.chain.faucet(a.pay_spk(), a.amount)
    W.blocks(4)
    W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    kk = W.D.proof_of_payment(p.hash())
    d_alice, d_bob = W.demand(p, p_sig, a_s), W.demand(b, b_sig, kk)
    W.blocks(1)
    ln, chain = keeper_paid(W)
    assert (W.verdict(d_alice), W.verdict(d_bob)) == (SETTLED, PAID) and (ln, chain) == (0, 100_000) and W.K.audit() == []
    W.close()
    held("pay one's own pay note's address and the old note's address, then have the keeper's own invoice paid from "
         "that note: the payee is paid once, the pay note reads SETTLED")


def an_invoice_at_the_keepers_own_node():
    W = World()
    n, sig, key, s, k = W.live_note(50_000)
    other, _osig, deposit_inv = W.D.deposit(W.user("friend").pub, 50_000, sha256(b"friend" * 5 + b"xx"), "friend's")
    for inv in (Invoice("keeper", n.release, n.amount, final_wait=6),  # the keeper's node is named as the payee
                Invoice("keeper", deposit_inv.payment_hash, n.amount, final_wait=6)):  # one of its own deposit invoices
        try:
            W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
        except Refused:
            pass
        W.tick()
    assert W.K.recs[n.hash()].state == LIVE and W.K.recs[other.hash()].state == DORMANT and W.K.audit() == []
    assert not any(p.state == SUCCEEDED for p in W.net.payments if p.payer == "keeper")
    W.close()
    held("ask for a withdrawal to an invoice that names the keeper's own node, or one of its own deposit invoices: "
         "nothing is paid, no deposit wakes")


if __name__ == "__main__":
    for attack in (secret_told_while_its_payment_is_in_flight, payout_secret_told_for_a_note_turned_into_new_ones,
                   a_demand_that_pays_its_own_note, inside_payment_after_the_pay_note_was_paid_on_the_chain,
                   inside_payment_after_alice_paid_her_own_pay_note, an_invoice_at_the_keepers_own_node):
        attack()
    print(f"{len(HELD)} attacks tried, none worked")
