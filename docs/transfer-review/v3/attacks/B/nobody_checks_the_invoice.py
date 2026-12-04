"""nobody_checks_the_invoice.py: rule U10 has no one to run it in the transfer.

In a deposit (SPEC 6.1) the payer holds the note and runs U10: the invoice's hash is the note's
`activate`, its amount the note's amount, and it names the note. That closes "hand over a good note
with an invoice that is not its price" (THREATS section 3). In the transfer the payer is Alice, and
she is not given Bob's note ("neither wallet needs to know"). So she cannot run U10. The proposal
does not ask Bob's wallet to run it before he passes the invoice on.

A dishonest keeper gives Bob a good note D and an invoice that names D in its words but carries the
hash of a deposit note of the keeper's own, for the same amount. Every condition of the proposal's
books holds for that other note. Alice pays it. Her pay note ends. Bob's note never wakes. There is no
default anywhere: Alice's demand is answered with the invoice's secret, and Bob has nothing to demand.
"""
from proposal import LIVE, World, invoice_details, sha256, signed, spec_details
from receipts import invoice_text
from wallet import promise_or_gift

W = World(tag="nu")
a, a_sig, a_key, a_rel, a_k = W.live_note(50_000, "alice")
bob = W.user("bob")
b_rel = sha256(sha256(b"bob release"))
d, d_sig = W.K.new_deposit(bob.pub, 20_000, b_rel, "bob")  # the note Bob is shown
shell_key = W.user("keeper-shell")
s, s_sig = W.K.new_deposit(shell_key.pub, 20_000, sha256(sha256(b"shell")), "shell")  # the keeper's own
inv = W.D.node.invoice(20_000, secret=W.K.deposit_secret(s.hash()), description=invoice_text(d))  # words: D; hash: shell

# What Bob's wallet would say, had it been asked (U10 run by the receiver):
print("U10 run by Bob before passing it on:", promise_or_gift(d, d_sig, invoice_hash=inv.payment_hash, invoice_amount=inv.amount,
                                          invoice_text=inv.description, keeper=W.K.key.pub, user=bob.pub, release=b_rel))
# Alice pays it, as the proposal describes.
specs = [{"user": a_key.pub, "amount": 20_000, "release": sha256(b"ap"), "payout": inv.payment_hash},
         {"user": a_key.pub, "amount": 30_000, "release": sha256(b"ac")}]
(p, p_sig), _ = W.D.reissue(a.hash(), specs, signed(a_key, "reissue", a, spec_details(specs)))
W.D.tell(a_rel)
k = W.D.pay(p.hash(), inv, signed(a_key, "pay", p, invoice_details(inv)))
print("Alice holds k; it wakes Bob's note:", sha256(k) == d.activate, "| Bob's note:", W.K.recs[d.hash()].state,
      "| the keeper's shell note:", W.K.recs[s.hash()].state)
pd = W.demand(p, p_sig, a_rel)
W.tick()
print("Alice demands her pay note:", W.verdict(pd), "| Bob can demand: no secret opens his note | audit:", W.K.audit())
assert W.K.recs[s.hash()].state == LIVE and W.verdict(pd) == "SETTLED"
W.close()
