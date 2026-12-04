"""Class 1/5 (small). SPEC D10: 'A request the books refuse costs the invoice's owner nothing.' Driver.reissue drops the invoices one by one
(node.drop) and only then signs. If the node refuses the SECOND drop (LND's CancelInvoice fails for an invoice that was settled meanwhile),
the first invoice is already cancelled and the request is refused: Bob1's invoice is dead, his note is never signed over, and
Driver.deposits has forgotten it, so even a payment that did arrive could not wake his note. Simulated by making the second drop fail."""
from common import *
W = World()
a, a_sig, a_key, a_s, a_k = W.live_note(amount=100_000)
b1k, b2k = W.user("bob1"), W.user("bob2")
b1, b1_sig, inv1 = W.D.deposit(b1k.pub, 40_000, sha256(b"b1"), "bob1")
b2, b2_sig, inv2 = W.D.deposit(b2k.pub, 40_000, sha256(b"b2"), "bob2")
specs = [{"user": a_key.pub, "amount": 40_000, "release": sha256(b"p1"), "payout": inv1.payment_hash, "consent": b1k.sign_msg(consent_message(b1.hash()))},
         {"user": a_key.pub, "amount": 40_000, "release": sha256(b"p2"), "payout": inv2.payment_hash, "consent": b2k.sign_msg(consent_message(b2.hash()))}]
node = W.net.node("keeper"); real = node.drop; calls = []
def flaky(h):
    calls.append(h)
    if len(calls) == 2: raise LightningError("node: invoice already settled")
    return real(h)
node.drop = flaky
try: W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
except Refused as e: print("request refused:", str(e)[:80])
print("alice's note:", W.K.recs[a.hash()].state, "| named invoices:", len(W.K.named))
print("bob1's invoice still at the node:", inv1.payment_hash in node.invoices, "| bob1 still tracked by the driver:", inv1.payment_hash in W.D.deposits)
pay = W.net.node("payer").pay(inv1)
print("someone pays bob1's invoice:", pay.state, "-", pay.why)
