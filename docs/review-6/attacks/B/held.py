"""Attacks that did not work. Each is run; each ends with the keeper having paid once and every demand reading in its favour."""
from common import *
from driver_tests import GOOD, alice_and_bob
from receipts import answer_with_payment, marker_script, TRUE, evidence_secret


def paid(W, *notes):
    """What the keeper paid for these notes, on the chain and over Lightning."""
    on_chain = sum(v for n in notes for t, o, v, h in W.chain.outputs_to(n.pay_spk()) if any(W.chain.get_tx(i.txid) is not None and W.chain.get_tx(i.txid)[0].vout[i.vout].spk == W.D.coins.spk for i in W.chain.get_tx(t)[0].vin))
    return on_chain + sum(p.amount for p in W.net.payments if p.payer == "keeper" and p.state == SUCCEEDED and any(p.payment_hash in n.settle_hashes() for n in notes))


def done(W, what, notes, owed, demands):
    W.blocks(14)
    got, verdicts = paid(W, *notes), [W.verdict(d) for d in demands]
    assert got == owed and all(v in GOOD for v in verdicts) and W.K.audit() == [] and not any("broke" in l for l in W.D.log), (what, got, owed, verdicts, W.K.audit())
    print(f"  held: {what}: the keeper paid {got:,}, demands read {verdicts}")
    W.close()


# 1. A demand on the old note is in a block. Before the look the user has it turned into new notes, opens the secret, and demands those too.
W = World(window=30)
n, sig, key, s, k = W.live_note(60_000)
W.blocks(4)
d1 = W.demand(n, sig, k)
specs = [{"user": key.pub, "amount": 60_000, "release": sha256(b"new" * 8)}]
[(c, csig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
W.look()
W.D.tell(s)
d2 = W.demand(c, csig, s)
done(W, "turn a note into a new one between its demand and the look, then open the secret after the keeper has paid", (n, c), 60_000, [d1, d2])

# 2. The same, with the secret opened before the look, and both demanded in one block.
W = World(window=30)
n, sig, key, s, k = W.live_note(60_000)
W.blocks(4)
specs = [{"user": key.pub, "amount": 30_000, "release": sha256(b"a" * 32)}, {"user": key.pub, "amount": 30_000, "release": sha256(b"b" * 32)}]
(a, asig), (b, bsig) = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
coins = [W.chain.faucet(p2wsh(W.purse_script), 100_000) for _ in range(3)]
for order in (0,):
    with W.chain.block():
        ds = [build_demand(x, t, co, W.purse, W.purse_script, p2wsh(W.purse_script)) for x, t, co in ((n, k, coins[0]), (a, s, coins[1]), (b, s, coins[2]))]
        assert all(W.chain.submit(d).ok for d in ds)
    for d, x in zip(ds, ((n, sig), (a, asig), (b, bsig))):
        W.bulletin[d.txid] = x
done(W, "demand the old note and both new ones in one block, with the secret shown only in the demands", (n, a, b), 60_000, ds)

# 3. The child is demanded in a block, and before the look the parent is asked for on the chain.
W = World(window=30)
n, sig, key, s, k = W.live_note(60_000)
W.blocks(4)
specs = [{"user": key.pub, "amount": 60_000, "release": sha256(b"new" * 8)}]
[(c, csig)] = W.D.reissue(n.hash(), specs, signed(key, "reissue", n, spec_details(specs)))
d2 = W.demand(c, csig, s)
W.D.withdraw_on_chain(n.hash(), signed(key, "withdraw on chain", n, [c.hash().hex()]))
done(W, "demand the new note, and before the look have the old one paid on the chain", (n, c), 60_000, [d2])

# 4. The user opens its release secret while its own node holds the withdrawal, then takes the payment, and demands.
W = World(window=30)
n, sig, key, s, k = W.live_note(60_000)
own = W.net.node("own", own_software=True)
inv = own.invoice(n.amount, payment_hash=n.release, final_wait=5)
W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
d = W.demand(n, sig, k)
W.D.tell(s)
W.tick()
own.settle(s)
done(W, "open the secret while one's own node holds the payment, take the payment after the keeper has answered", (n,), 60_000, [d])

# 5. One user pays another inside, and the invoice is paid from outside in the gap before the look.
W = World(window=30)
(a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
outside = W.net.node("somebody outside").pay(inv)  # the node has the money, and the software has not looked
assert outside.state == SUCCEEDED
try:
    W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
    raise AssertionError("named an invoice that was paid")
except Refused:
    pass
da, db = W.demand(a, a_sig, a_k), W.demand(b, b_sig, outside.secret)
done(W, "name an invoice of the keeper's own that was paid from outside a moment ago", (a, b), 160_000, [da, db])

# 6. The pay note is demanded in a block, and before the look its owner has the keeper pay the invoice inside.
W = World(window=30)
(a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
(p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
W.D.tell(a_s)
dp = W.demand(p, p_sig, a_s)
W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
db = W.demand(b, b_sig, W.D.proof_of_payment(p.hash()))
done(W, "demand the pay note, and before the look have its invoice paid inside", (a, p, b), 60_000, [dp, db])

# 7. The other way round: the keeper has paid the pay note on the chain, and its owner asks for the invoice to be paid inside.
W = World(window=30)
(a, a_sig, a_key, a_s, a_k), (b, b_sig, bob, b_s, inv), specs = alice_and_bob(W)
(p, p_sig), (c, c_sig) = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
W.D.tell(a_s)
dp = W.demand(p, p_sig, a_s)
W.look()
try:
    W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
    raise AssertionError("paid inside after it was paid on the chain")
except Refused:
    pass
done(W, "have the invoice paid inside after the pay note was paid on the chain", (a, p, b), 60_000, [dp])

# 8. The stranger's gift: a user pays its own address before the look, demands, and withdraws over Lightning after the answer points at the gift.
W = World(window=30)
n, sig, key, s, k = W.live_note(60_000)
W.chain.faucet(n.pay_spk(), n.amount)
W.blocks(4)
d = W.demand(n, sig, k)
W.tick()
assert W.verdict(d) == PAID_EARLIER and paid(W, n) == 0
inv = W.net.node("w").invoice(n.amount, secret=s, final_wait=3)
W.D.withdraw(n.hash(), inv, signed(key, "withdraw", n, invoice_details(inv)))
done(W, "have the keeper point at one's own payment, then withdraw", (n,), 60_000, [d])
