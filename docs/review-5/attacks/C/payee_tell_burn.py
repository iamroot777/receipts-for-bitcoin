"""Class 2. The payee of an invoice that a pay note names, with no keeper collusion, ends the payer's note
without being paid, by showing the keeper the invoice's secret (Driver.tell is open to anyone, SPEC D6).
Two timings: (a) before the payer has even opened her old secret, (b) while the keeper's payment is in flight."""
from common import *

# (a) the pay note is signed; Bob (an outside payee with his own software) never takes a payment, and says S to the keeper.
W = World()
a, a_sig, a_key, a_s, a_k = W.live_note(amount=100_000)
S = sha256(b"bob-secret-S")  # preimage of Bob's invoice; only Bob knows it
bob_invoice_hash = sha256(S)
specs = [{"user": a_key.pub, "amount": 100_000, "release": sha256(b"alice-new-release"), "payout": bob_invoice_hash, "label": "pays bob"}]
(c, c_sig), = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
print("before:", W.K.recs[c.hash()].state)
W.D.tell(S)                      # Bob, who has not been paid and will not be, shows the keeper S
print("after Bob tells S, pay note is:", W.K.recs[c.hash()].state, "| keeper paid anything over LN:", [p for p in W.net.payments if p.payer == "keeper"])
W.D.tell(a_s)                    # Alice, trusting her note, opens her old release secret
d = W.demand(c, c_sig, a_s)
W.blocks(2)
print("Alice demands her pay note; verdict:", W.verdict(d), "| sats the keeper paid Alice or Bob:",
      sum(v for _t, _o, v, _h in W.chain.outputs_to(c.pay_spk())), "| audit:", W.K.audit())

# (b) in flight: keeper pays Bob's hold invoice, Bob tells S then cancels the payment
W = World()
a, a_sig, a_key, a_s, a_k = W.live_note(amount=100_000)
crowd = W.net.node("bob", own_software=True)
inv = crowd.invoice(100_000, payment_hash=bob_invoice_hash, final_wait=3)
specs = [{"user": a_key.pub, "amount": 100_000, "release": sha256(b"alice-new-release"), "payout": bob_invoice_hash, "label": "pays bob"}]
(c, c_sig), = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
W.D.tell(a_s)
W.D.pay(c.hash(), inv, signed(a_key, "pay", c, invoice_details(inv)))
print("(b) state while HTLC held:", W.K.recs[c.hash()].state)
W.D.tell(S); crowd.cancel(bob_invoice_hash); W.tick()
print("(b) Bob told S then cancelled. note:", W.K.recs[c.hash()].state, "| keeper's payment:", W.net.payments[-1].state)
d = W.demand(c, c_sig, a_s); W.blocks(2)
print("(b) demand verdict:", W.verdict(d), "| paid to Alice's note address:", sum(v for _t, _o, v, _h in W.chain.outputs_to(c.pay_spk())))
